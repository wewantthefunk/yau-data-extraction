"""Read-only GraphQL client for the YAU admin API."""

from __future__ import annotations

import time
from typing import Any, Iterator

import requests

from .auth import TIMEOUT, YauAuth, YauAuthError

# Words that mean an operation changes data. The client refuses these, so this
# program can only ever read from YAU.
_WRITE_PREFIXES = ("mutation",)


class YauApiError(Exception):
    pass


class YauClient:
    def __init__(self, auth: YauAuth, session: requests.Session | None = None,
                 max_retries: int = 3, backoff: float = 2.0):
        self.auth = auth
        self.session = session or auth.session
        self.base_url = auth.base_url
        self.max_retries = max_retries
        self.backoff = backoff

    def query(self, operation: str, query: str, variables: dict | None = None,
              read_replica: bool = False) -> dict[str, Any]:
        if query.lstrip().lower().startswith(_WRITE_PREFIXES):
            raise YauApiError(f"{operation}: this client is read-only; mutations are not allowed")
        path, param = ("/api/read/graphql", "q") if read_replica else ("/api/graphql", "f")
        refreshed = False
        for attempt in range(1, self.max_retries + 1):
            headers = {
                "accept": "*/*",
                "content-type": "application/json",
                "x-client-site": "admin",
                "authorization": f"Bearer {self.auth.access_token()}",
            }
            if self.auth.tokens.device_token:
                headers["x-device-token"] = self.auth.tokens.device_token
            try:
                resp = self.session.post(
                    f"{self.base_url}{path}", params={param: operation},
                    json={"operationName": operation, "variables": variables or {}, "query": query},
                    headers=headers, timeout=TIMEOUT)
            except requests.RequestException as exc:
                if attempt == self.max_retries:
                    raise YauApiError(f"{operation}: network error {exc}") from exc
                time.sleep(self.backoff * attempt)
                continue
            if resp.status_code == 401 and not refreshed:
                self.auth.refresh()  # token rejected early; try once more with a fresh one
                refreshed = True
                continue
            if resp.status_code >= 500 and attempt < self.max_retries:
                time.sleep(self.backoff * attempt)
                continue
            body = resp.json()
            errors = body.get("errors") or []
            if any((e.get("extensions") or {}).get("code") == "UNAUTHENTICATED" for e in errors) and not refreshed:
                self.auth.refresh()
                refreshed = True
                continue
            if errors:
                raise YauApiError(f"{operation}: " + "; ".join(e.get("message", "?") for e in errors))
            return body["data"]
        raise YauApiError(f"{operation}: gave up after {self.max_retries} attempts")

    def paginate(self, operation: str, query: str, variables: dict, result_key: str,
                 page_size: int = 100, read_replica: bool = False) -> Iterator[dict]:
        """Yield every result across pages. YAU paging is 0-based: {page, pageSize}."""
        page = 0
        seen = 0
        while True:
            vars_ = dict(variables)
            vars_["paging"] = {**variables.get("paging", {}), "page": page, "pageSize": page_size}
            data = self.query(operation, query, vars_, read_replica=read_replica)[result_key]
            results = data.get("results") or []
            yield from results
            seen += len(results)
            paging = data.get("paging") or data  # orderSearch puts total at top level
            total = paging.get("total")
            if not results or (total is not None and seen >= total):
                return
            page += 1


REGISTRATION_FILTERS = """
query registrationFilters { registrationFilters { status { id value } } }"""


def smoke_test(client: YauClient) -> list[str]:
    """Cheap read that proves auth works: list registration statuses."""
    data = client.query("registrationFilters", REGISTRATION_FILTERS)
    return [s["id"] for s in data["registrationFilters"]["status"]]


__all__ = ["YauClient", "YauApiError", "YauAuthError", "smoke_test"]
