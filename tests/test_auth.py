import base64
import json
import os
import stat

import pytest

from yau_sync.auth import TokenStore, TwoFactorRequired, YauAuth, YauAuthError
from yau_sync.client import YauApiError, YauClient, smoke_test

NOW = 1_800_000_000


def jwt(exp: int, iat: int = NOW) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'HS512'})}.{enc({'exp': exp, 'iat': iat, 'id': 1})}.sig"


class FakeResponse:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def json(self):
        return self._body


class FakeSession:
    """Records requests and replays queued responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, params=None, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "json": json, "headers": headers})
        return self.responses.pop(0)


def make(tmp_path, responses, tokens=None):
    store = TokenStore(tmp_path / "tokens.json")
    if tokens:
        auth0 = YauAuth(store=store, session=FakeSession([]), clock=lambda: NOW)
        auth0.tokens.__dict__.update(tokens)
        store.save(auth0.tokens)
    session = FakeSession(responses)
    return YauAuth(store=store, session=session, clock=lambda: NOW), session


def test_login_without_2fa_saves_tokens_privately(tmp_path):
    auth, s = make(tmp_path, [FakeResponse({"data": {"authentication": {
        "accessToken": jwt(NOW + 3600), "refreshToken": jwt(NOW + 172800), "twoFactorRequired": False}}})])
    auth.login("a@b.com", "pw")
    assert s.calls[0]["params"] == {"f": "authentication"}
    assert "authorization" not in s.calls[0]["headers"]
    assert s.calls[0]["headers"]["x-client-site"] == "admin"
    mode = stat.S_IMODE(os.stat(tmp_path / "tokens.json").st_mode)
    assert mode == 0o600
    assert TokenStore(tmp_path / "tokens.json").load().access_token == auth.tokens.access_token


def test_login_with_2fa_then_verify_trusts_device(tmp_path):
    auth, s = make(tmp_path, [
        FakeResponse({"data": {"authentication": {"twoFactorRequired": True, "twoFactorToken": "tf-123",
                                                  "phoneMasked": "***-1234"}}}),
        FakeResponse({"data": {"verifyTwoFactor": {"accessToken": jwt(NOW + 3600),
                                                   "refreshToken": jwt(NOW + 172800), "deviceToken": "dev-abc"}}}),
    ])
    with pytest.raises(TwoFactorRequired) as e:
        auth.login("a@b.com", "pw")
    assert e.value.phone_masked == "***-1234"
    auth.verify_two_factor(e.value.two_factor_token, "654321")
    assert s.calls[1]["headers"]["authorization"] == "Bearer tf-123"
    assert s.calls[1]["json"]["variables"]["trustDevice"] is True
    assert auth.tokens.device_token == "dev-abc"


def test_access_token_refreshes_when_close_to_expiry_and_rotates(tmp_path):
    old_refresh = jwt(NOW + 100000)
    new_refresh = jwt(NOW + 172800)
    auth, s = make(tmp_path, [FakeResponse({"data": {"refreshToken": {
        "accessToken": jwt(NOW + 3600), "refreshToken": new_refresh}}})],
        tokens={"access_token": jwt(NOW + 60), "refresh_token": old_refresh, "device_token": "dev"})
    tok = auth.access_token()
    assert s.calls[0]["params"] == {"f": "refreshToken"}
    assert s.calls[0]["json"]["variables"] == {"token": old_refresh}
    assert s.calls[0]["headers"]["x-device-token"] == "dev"
    assert auth.tokens.refresh_token == new_refresh
    assert tok == auth.tokens.access_token


def test_no_refresh_when_token_still_fresh(tmp_path):
    auth, s = make(tmp_path, [], tokens={"access_token": jwt(NOW + 3000), "refresh_token": jwt(NOW + 9999)})
    auth.access_token()
    assert s.calls == []


def test_expired_refresh_token_asks_for_login(tmp_path):
    auth, _ = make(tmp_path, [], tokens={"access_token": jwt(NOW - 10), "refresh_token": jwt(NOW - 1)})
    with pytest.raises(YauAuthError, match="yau login"):
        auth.access_token()


def test_keeps_old_refresh_token_if_not_rotated(tmp_path):
    old = jwt(NOW + 100000)
    auth, _ = make(tmp_path, [FakeResponse({"data": {"refreshToken": {"accessToken": jwt(NOW + 3600)}}})],
                   tokens={"access_token": jwt(NOW + 10), "refresh_token": old})
    auth.refresh()
    assert auth.tokens.refresh_token == old


def test_graphql_errors_raise(tmp_path):
    auth, _ = make(tmp_path, [FakeResponse({"errors": [{"message": "Invalid credentials"}]})])
    with pytest.raises(YauAuthError, match="Invalid credentials"):
        auth.login("a@b.com", "bad")


def test_client_refuses_mutations(tmp_path):
    auth, _ = make(tmp_path, [], tokens={"access_token": jwt(NOW + 3000), "refresh_token": jwt(NOW + 9999)})
    with pytest.raises(YauApiError, match="read-only"):
        YauClient(auth).query("x", "mutation x { y }")


def test_client_retries_once_after_401(tmp_path):
    auth, s = make(tmp_path, [
        FakeResponse({}, status=401),
        FakeResponse({"data": {"refreshToken": {"accessToken": jwt(NOW + 3600), "refreshToken": jwt(NOW + 172800)}}}),
        FakeResponse({"data": {"registrationFilters": {"status": [{"id": "Active"}, {"id": "In Cart/Not Completed"}]}}}),
    ], tokens={"access_token": jwt(NOW + 3000), "refresh_token": jwt(NOW + 9999)})
    assert smoke_test(YauClient(auth)) == ["Active", "In Cart/Not Completed"]
    assert [c["params"] for c in s.calls] == [{"f": "registrationFilters"}, {"f": "refreshToken"}, {"f": "registrationFilters"}]


def test_paginate_walks_all_pages(tmp_path):
    page = lambda items, total: FakeResponse({"data": {"franchiseEvents": {"paging": {"total": total}, "results": items}}})
    auth, s = make(tmp_path, [page([{"id": 1}, {"id": 2}], 3), page([{"id": 3}], 3)],
                   tokens={"access_token": jwt(NOW + 3000), "refresh_token": jwt(NOW + 9999)})
    ids = [r["id"] for r in YauClient(auth).paginate("eventsQuery", "query eventsQuery { x }", {"input": {}}, "franchiseEvents", page_size=2)]
    assert ids == [1, 2, 3]
    assert [c["json"]["variables"]["paging"]["page"] for c in s.calls] == [0, 1]


def test_two_step_login_saves_pending_then_verify_clears_it(tmp_path, monkeypatch):
    from yau_sync import cli
    store_path = tmp_path / "tokens.json"
    responses = [
        FakeResponse({"data": {"authentication": {"twoFactorRequired": True, "twoFactorToken": "tf-9",
                                                  "emailMasked": "c***@x.com"}}}),
        FakeResponse({"data": {"sendTwoFactorCode": {"success": True, "twoFactorToken": "tf-10"}}}),
        FakeResponse({"data": {"verifyTwoFactor": {"accessToken": jwt(NOW + 3600),
                                                   "refreshToken": jwt(NOW + 172800), "deviceToken": "dev"}}}),
    ]
    session = FakeSession(responses)
    real_auth = cli.YauAuth
    monkeypatch.setattr(cli, "YauAuth", lambda store: real_auth(store=store, session=session, clock=lambda: NOW))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setenv("YAU_EMAIL", "a@b.com")
    monkeypatch.setenv("YAU_PASSWORD", "pw")
    base = ["--token-file", str(store_path), "--env-file", str(tmp_path / "none")]
    assert cli.main(base + ["login"]) == 0
    assert session.calls[1]["params"] == {"f": "sendTwoFactorCode"}
    assert session.calls[1]["json"]["variables"] == {"channel": "email"}
    assert session.calls[1]["headers"]["authorization"] == "Bearer tf-9"
    assert TokenStore(store_path).load().pending_two_factor == "tf-10"
    assert cli.main(base + ["verify", "123456"]) == 0
    saved = TokenStore(store_path).load()
    assert saved.pending_two_factor == "" and saved.device_token == "dev"
    assert session.calls[2]["headers"]["authorization"] == "Bearer tf-10"


def test_env_file_loader(tmp_path, monkeypatch):
    from yau_sync.cli import load_env_file
    f = tmp_path / ".env"
    f.write_text('# c\nexport YAU_EMAIL="x@y.com"\nYAU_PASSWORD=\'p=w\'\n')
    monkeypatch.delenv("YAU_EMAIL", raising=False)
    monkeypatch.delenv("YAU_PASSWORD", raising=False)
    load_env_file(f)
    assert os.environ["YAU_EMAIL"] == "x@y.com" and os.environ["YAU_PASSWORD"] == "p=w"


def test_send_two_factor_code_rejects_bad_channel_and_failure(tmp_path):
    auth, s = make(tmp_path, [FakeResponse({"data": {"sendTwoFactorCode": {"success": False,
                                                                           "messages": ["Too many attempts"]}}})])
    with pytest.raises(YauAuthError, match="channel"):
        auth.send_two_factor_code("tf", "fax")
    with pytest.raises(YauAuthError, match="Too many attempts"):
        auth.send_two_factor_code("tf", "email")


def test_send_two_factor_code_keeps_token_if_none_returned(tmp_path):
    auth, _ = make(tmp_path, [FakeResponse({"data": {"sendTwoFactorCode": {"success": True}}})])
    assert auth.send_two_factor_code("tf-1", "email") == "tf-1"
    assert auth.tokens.pending_two_factor == "tf-1"
