import json
import os
import stat
from datetime import date

from yau_sync.export import save_snapshot, take_snapshot
from test_auth import NOW, FakeResponse, FakeSession, jwt, make
from yau_sync.client import YauClient


def test_snapshot_fetches_all_three_and_saves_privately(tmp_path):
    ev = FakeResponse({"data": {"franchiseEvents": {"paging": {"total": 1}, "results": [{"id": 1}]}}})
    reg = FakeResponse({"data": {"registrationSearch": {"paging": {"total": 1}, "results": [{"id": 2}]}}})
    ords = FakeResponse({"data": {"orderSearch": {"total": 1, "results": [{"id": 3}]}}})
    auth, s = make(tmp_path, [ev, reg, ords], tokens={"access_token": jwt(NOW + 3000), "refresh_token": jwt(NOW + 9999)})
    snap = take_snapshot(YauClient(auth), orders_since=date(2026, 12, 1))
    assert snap.counts() == {"events": 1, "registrations": 1, "orders": 1}
    v = [c["json"]["variables"] for c in s.calls]
    assert v[0]["input"] == {"classType": ["class"]}
    assert v[1]["paging"]["sortBy"] == ["id"]
    assert v[2]["input"] == {"dateFrom": "2026-12-01"}
    for c in s.calls:
        q = c["json"]["query"]
        assert "paymentMethod" not in q and "data" not in q.split("payments", 1)[-1].split("}", 1)[0]
    day = save_snapshot(snap, tmp_path / "raw")
    assert json.loads((day / "orders.json").read_text())["results"] == [{"id": 3}]
    assert stat.S_IMODE(os.stat(day / "registrations.json").st_mode) == 0o600
