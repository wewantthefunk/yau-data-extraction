"""Sign-in and token handling for the YAU admin API.

What we learned from the YAU admin web app (discovery, 2026-12-22):

* GraphQL endpoints (same origin as the admin site):
    POST /api/graphql?f=<operationName>        (queries and mutations)
    POST /api/read/graphql?q=<operationName>   (read replica, queries only)
* Every request sends these headers:
    content-type: application/json
    x-client-site: admin
    authorization: Bearer <access token>        (omitted when signing in)
    x-device-token: <device token>              (identifies a trusted device)
* Access token: HS512 JWT, lives 60 minutes.
  Refresh token: JWT, lives 48 hours.
  Device token: opaque 64-char string, issued when a device is trusted after 2FA.
* Sign-in mutations (from the site's own code):
    authentication(email, password, scope: "ADMIN")
        -> accessToken refreshToken twoFactorRequired twoFactorToken phoneMasked emailMasked
    verifyTwoFactor(code, deviceName, trustDevice)
        -> accessToken refreshToken deviceToken
    sendTwoFactorCode(channel: "email" | "sms")
        -> success messages twoFactorToken   (bearer = twoFactorToken)
    refreshToken(token)
        -> accessToken refreshToken

Open questions to confirm against the live API (see HANDOFF.md):
  1. The twoFactorToken goes in "authorization: Bearer <twoFactorToken>" for
     verifyTwoFactor and sendTwoFactorCode (confirmed in the site's own code).
  2. Whether refreshToken rotates (returns a new 48h refresh token each time).
     If it does, refreshing at least every 48h keeps the session alive forever.
"""

from __future__ import annotations

import base64
import json
import os
import stat
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import requests

BASE_URL = os.environ.get("YAU_BASE_URL", "https://registration.youthathletesunited.com")
DEFAULT_TOKEN_FILE = Path(
    os.environ.get("YAU_TOKEN_FILE", Path.home() / ".config" / "yau-sync" / "tokens.json")
)
# Refresh when the access token has less than this many seconds left.
REFRESH_MARGIN_SECONDS = 5 * 60
TIMEOUT = 30

AUTHENTICATION = """
mutation authentication($email: String!, $password: String!) {
  authentication(email: $email, password: $password, scope: "ADMIN") {
    accessToken refreshToken twoFactorRequired twoFactorToken phoneMasked emailMasked
  }
}"""

VERIFY_TWO_FACTOR = """
mutation verifyTwoFactor($code: String!, $deviceName: String, $trustDevice: Boolean) {
  verifyTwoFactor(code: $code, deviceName: $deviceName, trustDevice: $trustDevice) {
    accessToken refreshToken deviceToken
  }
}"""

# Ask YAU to (re)send the 2FA code by "email" or "sms". Sent with the
# twoFactorToken as the bearer; the reply may carry a replacement twoFactorToken.
SEND_TWO_FACTOR_CODE = """
mutation sendTwoFactorCode($channel: String!) {
  sendTwoFactorCode(channel: $channel) { success messages twoFactorToken }
}"""
TWO_FACTOR_CHANNELS = ("email", "sms")

REFRESH_TOKEN = """
mutation refreshToken($token: String!) {
  refreshToken(token: $token) { accessToken refreshToken }
}"""


class YauAuthError(Exception):
    """Sign-in or refresh failed; a person needs to run `yau login` again."""


class TwoFactorRequired(YauAuthError):
    def __init__(self, two_factor_token: str, phone_masked: str | None, email_masked: str | None):
        super().__init__("YAU sent a two-factor code")
        self.two_factor_token = two_factor_token
        self.phone_masked = phone_masked
        self.email_masked = email_masked


def jwt_claims(token: str) -> dict[str, Any]:
    """Decode a JWT payload WITHOUT verifying it (we only need exp/iat)."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception as exc:  # noqa: BLE001
        raise YauAuthError(f"Not a JWT: {exc}") from exc


@dataclass
class Tokens:
    access_token: str = ""
    refresh_token: str = ""
    device_token: str = ""
    # Set between `yau login` and `yau verify <code>` when YAU asks for 2FA.
    pending_two_factor: str = ""
    updated_at: float = field(default_factory=time.time)

    def access_expires_at(self) -> float:
        return float(jwt_claims(self.access_token).get("exp", 0)) if self.access_token else 0.0

    def refresh_expires_at(self) -> float:
        return float(jwt_claims(self.refresh_token).get("exp", 0)) if self.refresh_token else 0.0


class TokenStore:
    """Tokens in a JSON file only the owner can read (chmod 600)."""

    def __init__(self, path: Path = DEFAULT_TOKEN_FILE):
        self.path = Path(path)

    def load(self) -> Tokens:
        if not self.path.exists():
            return Tokens()
        data = json.loads(self.path.read_text())
        keys = ("access_token", "refresh_token", "device_token", "pending_two_factor")
        return Tokens(**{k: data.get(k, "") for k in keys},
                      updated_at=data.get("updated_at", 0.0))

    def save(self, tokens: Tokens) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tokens.updated_at = time.time()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(tokens), indent=2))
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        tmp.replace(self.path)  # atomic, so a crash never leaves half a file


class YauAuth:
    def __init__(self, store: TokenStore | None = None, session: requests.Session | None = None,
                 base_url: str = BASE_URL, clock: Callable[[], float] = time.time):
        self.store = store or TokenStore()
        self.session = session or requests.Session()
        self.base_url = base_url.rstrip("/")
        self.clock = clock
        self.tokens = self.store.load()

    # -- low level -----------------------------------------------------------
    def _post(self, operation: str, query: str, variables: dict, bearer: str | None = None) -> dict:
        headers = {"accept": "*/*", "content-type": "application/json", "x-client-site": "admin"}
        if bearer:
            headers["authorization"] = f"Bearer {bearer}"
        if self.tokens.device_token:
            headers["x-device-token"] = self.tokens.device_token
        resp = self.session.post(
            f"{self.base_url}/api/graphql",
            params={"f": operation},
            json={"operationName": operation, "variables": variables, "query": query},
            headers=headers,
            timeout=TIMEOUT,
        )
        if resp.status_code >= 500:
            raise YauAuthError(f"{operation}: YAU server error {resp.status_code}")
        body = resp.json()
        if body.get("errors"):
            messages = "; ".join(e.get("message", "?") for e in body["errors"])
            raise YauAuthError(f"{operation}: {messages}")
        return body["data"][operation]

    # -- sign in -------------------------------------------------------------
    def login(self, email: str, password: str) -> Tokens:
        """Sign in. Raises TwoFactorRequired if YAU sends a code."""
        data = self._post("authentication", AUTHENTICATION, {"email": email, "password": password})
        if data.get("twoFactorRequired"):
            raise TwoFactorRequired(data.get("twoFactorToken") or "", data.get("phoneMasked"),
                                    data.get("emailMasked"))
        return self._store(data)

    def save_pending_two_factor(self, two_factor_token: str) -> None:
        self.tokens.pending_two_factor = two_factor_token
        self.store.save(self.tokens)

    def send_two_factor_code(self, two_factor_token: str, channel: str) -> str:
        """Have YAU send the code by email or SMS. Returns the token to verify with."""
        if channel not in TWO_FACTOR_CHANNELS:
            raise YauAuthError(f"2FA channel must be one of {', '.join(TWO_FACTOR_CHANNELS)}")
        data = self._post("sendTwoFactorCode", SEND_TWO_FACTOR_CODE, {"channel": channel},
                          bearer=two_factor_token)
        if data.get("success") is False:
            raise YauAuthError("sendTwoFactorCode: " + "; ".join(data.get("messages") or ["failed"]))
        token = data.get("twoFactorToken") or two_factor_token
        self.save_pending_two_factor(token)
        return token

    def verify_two_factor(self, two_factor_token: str, code: str,
                          device_name: str = "yau-sync", trust_device: bool = True) -> Tokens:
        data = self._post("verifyTwoFactor", VERIFY_TWO_FACTOR,
                          {"code": code, "deviceName": device_name, "trustDevice": trust_device},
                          bearer=two_factor_token)
        return self._store(data)

    # -- refresh -------------------------------------------------------------
    def refresh(self) -> Tokens:
        if not self.tokens.refresh_token:
            raise YauAuthError("No refresh token saved. Run `yau login`.")
        if self.tokens.refresh_expires_at() <= self.clock():
            raise YauAuthError("Refresh token expired. Run `yau login`.")
        data = self._post("refreshToken", REFRESH_TOKEN, {"token": self.tokens.refresh_token})
        return self._store(data)

    def access_token(self) -> str:
        """A valid access token, refreshing first if it is about to expire."""
        if not self.tokens.access_token:
            raise YauAuthError("Not signed in. Run `yau login`.")
        if self.tokens.access_expires_at() - self.clock() < REFRESH_MARGIN_SECONDS:
            self.refresh()
        return self.tokens.access_token

    # -- helpers -------------------------------------------------------------
    def _store(self, data: dict) -> Tokens:
        if not data.get("accessToken"):
            raise YauAuthError("YAU returned no access token")
        self.tokens.access_token = data["accessToken"]
        # Keep the old refresh token if YAU doesn't rotate it.
        self.tokens.refresh_token = data.get("refreshToken") or self.tokens.refresh_token
        self.tokens.device_token = data.get("deviceToken") or self.tokens.device_token
        self.tokens.pending_two_factor = ""
        self.store.save(self.tokens)
        return self.tokens

    def status(self) -> dict[str, Optional[str]]:
        """Expiry times only; never the token values."""
        def fmt(ts: float) -> Optional[str]:
            return time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(ts)) if ts else None
        return {
            "signed_in": "yes" if self.tokens.access_token else "no",
            "access_expires": fmt(self.tokens.access_expires_at()),
            "refresh_expires": fmt(self.tokens.refresh_expires_at()),
            "trusted_device": "yes" if self.tokens.device_token else "no",
            "waiting_for_2fa": "yes" if self.tokens.pending_two_factor else "no",
            "token_file": str(self.store.path),
        }
