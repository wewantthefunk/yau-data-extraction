"""Fetch everything the reports need from YAU and save it as a dated JSON snapshot."""

from __future__ import annotations

import json
import os
import stat
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from . import queries
from .client import YauClient

PAGE_SIZE = 100


@dataclass
class Snapshot:
    taken_at: str
    events: list[dict[str, Any]]
    registrations: list[dict[str, Any]]
    orders: list[dict[str, Any]]

    def counts(self) -> dict[str, int]:
        return {"events": len(self.events), "registrations": len(self.registrations), "orders": len(self.orders)}


def fetch_events(client: YauClient) -> list[dict]:
    """Every class, any status (the reports filter later)."""
    return list(client.paginate("eventsQuery", queries.EVENTS, {"input": {"classType": ["class"]}},
                                "franchiseEvents", page_size=PAGE_SIZE))


def fetch_registrations(client: YauClient) -> list[dict]:
    variables = {"input": {}, "paging": {"sortBy": ["id"], "sortAsc": [False]}}
    return list(client.paginate("registrationSearch", queries.REGISTRATIONS, variables,
                                "registrationSearch", page_size=PAGE_SIZE))


def fetch_orders(client: YauClient, since: date | None = None) -> list[dict]:
    input_ = {"dateFrom": since.isoformat()} if since else {}
    return list(client.paginate("orderSearchQuery", queries.ORDERS, {"input": input_},
                                "orderSearch", page_size=PAGE_SIZE))


def take_snapshot(client: YauClient, orders_since: date | None = None) -> Snapshot:
    return Snapshot(
        taken_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        events=fetch_events(client),
        registrations=fetch_registrations(client),
        orders=fetch_orders(client, orders_since),
    )


def save_snapshot(snap: Snapshot, root: Path) -> Path:
    """Write <root>/<YYYY-MM-DD>/{events,registrations,orders}.json, owner-only (contains parent contacts)."""
    day = root / snap.taken_at[:10]
    day.mkdir(parents=True, exist_ok=True)
    os.chmod(day, stat.S_IRWXU)
    for name in ("events", "registrations", "orders"):
        path = day / f"{name}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"taken_at": snap.taken_at, "results": getattr(snap, name)}, indent=1))
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        tmp.replace(path)
    return day
