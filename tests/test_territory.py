
from yau_sync import rules, sync
from yau_sync.client import YauClient
from yau_sync.export import Snapshot, save_snapshot, take_snapshot
from yau_sync.writer import merge_kept
from test_auth import NOW, FakeResponse, jwt, make
from test_rules import TODAY, ev

AA, LMS, OTHER = 1, 16, 99
IN, OUT, UNKNOWN = "In territory", "Out of territory (OOT)", "Unknown"
TERRITORY = {"territories": [{"id": 970, "franchisorId": AA, "zipcodes": ["21093"]},
                             {"id": 1141, "franchisorId": LMS, "zipcodes": ["21093"]}],
             "defaults": {"1": 970, "16": "1141"}}  # YAU mixes numbers and strings here


def cls(id_, venue, franchisor=LMS, zipcode="21093", marks=(), **kw):
    name = "Amazing Athletes" if franchisor == AA else "Little Medical School - Doctor"
    return ev(id_, venue=venue, program=name) | {
        "program": {"name": name, "franchisorId": franchisor}, "franchise": {"id": 5},
        "location": {"name": venue, "zipcode": zipcode, "locationTerritoryOverrides": [
            {"franchisorId": f, "territoryId": t, "outOfTerritory": o} for f, t, o in marks]}} | kw


def index(*events, territory=TERRITORY):
    return rules.Index.build(list(events), [], [], today=TODAY, territory=territory)


def accounts(ix):
    return {r[0]: dict(zip(rules.ACCOUNTS_HEADERS, r)) for r in rules.accounts_rows(ix, [])}


def test_oot_in_territory_and_no_flag_from_mocked_yau(tmp_path):
    events = [cls(1, "Beth Tfiloh", zipcode="21208", marks=[(LMS, 1141, True)]), cls(2, "Lutherville"),
              cls(3, "No Flag", franchisor=OTHER, zipcode="21208")]
    replies = [{"franchiseEvents": {"paging": {"total": 3}, "results": events}},
               {"registrationSearch": {"paging": {"total": 0}, "results": []}},
               {"orderSearch": {"total": 0, "results": []}},
               {"franchiseTerritories": [{**t, "zipcodes": [{"zipcode": z} for z in t["zipcodes"]]}
                                         for t in TERRITORY["territories"]]},
               {"franchise": {"id": 5, "parentFranchiseId": None,
                              "settings": {"defaultOutOfTerritoryMap": TERRITORY["defaults"]}}}]
    auth, session = make(tmp_path, [FakeResponse({"data": d}) for d in replies],
                         tokens={"access_token": jwt(NOW + 3000), "refresh_token": jwt(NOW + 9999)})
    snap = take_snapshot(YauClient(auth))
    assert all(c["json"]["query"].lstrip().startswith("query") for c in session.calls)
    assert snap.territory == TERRITORY
    snap = sync.load_snapshot(save_snapshot(snap, tmp_path / "raw"))  # survives a save and reload

    built = sync.build(snap, today=TODAY)
    acc = {r[0]: r for r in next(s for s in built.specs if s.tab == "Accounts").rows}
    assert {v: r[12] for v, r in acc.items()} == {"Beth Tfiloh": OUT, "Lutherville": IN, "No Flag": UNKNOWN}
    classes = next(s for s in built.specs if s.tab == "Classes" and s.spreadsheet_id == sync.SALES)
    assert {r[0]: r[14] for r in classes.rows} == {1: OUT, 2: IN, 3: UNKNOWN}
    assert sync.summary(built)[1].endswith("; OOT venues: 1 (Beth Tfiloh)")


def test_mark_wins_over_zip_and_unmarked_outside_zip_is_automatic():
    ix = index()
    status = lambda **kw: rules.territory_status(ix, cls(1, "V", **kw))
    assert status(marks=[(LMS, 1141, True)]) == (OUT, "marked in YAU")
    assert status(zipcode="21210", marks=[(LMS, 1141, False)]) == (IN, "marked in YAU")
    assert status(zipcode="21210") == (OUT, "automatic: zip 21210 is not in the territory")
    assert status(marks=[(AA, 970, True)])[0] == IN  # another brand's mark does not apply


def test_venue_is_oot_if_any_active_class_is_and_note_says_they_disagree():
    marks = [(LMS, 1141, True), (AA, 970, False)]
    a = accounts(index(cls(1, "Mixed", LMS, "21210", marks), cls(2, "Mixed", AA, "21210", marks),
                       cls(3, "Past", LMS, "21093", status="Archived"), cls(4, "Past", AA, "21210"),
                       cls(5, "Plain")))
    assert a["Mixed"]["Territory status"] == OUT
    assert a["Mixed"]["Territory note"].startswith("Classes disagree. Amazing Athletes: In territory")
    assert a["Past"]["Territory status"] == OUT and "disagree" not in a["Past"]["Territory note"]  # active only
    assert (a["Plain"]["Territory status"], a["Plain"]["Territory note"]) == (IN, "")


def test_old_snapshot_without_territory_data_is_unknown():
    ix = index(cls(1, "V", marks=[(LMS, 1141, True)]), territory=None)
    assert accounts(ix)["V"]["Territory status"] == UNKNOWN


def test_accounts_a_to_l_unchanged_and_main_contact_kept():
    assert rules.ACCOUNTS_HEADERS[:12] == [
        "Venue", "Type", "Brands", "Programs", "Active enrollments", "Capacity", "% full",
        "Revenue last 90 days", "Revenue prior 90 days", "Trend", "Main contact", "Last updated"]
    assert rules.ACCOUNTS_HEADERS[12] == "Territory status"
    built = sync.build(Snapshot("", [cls(1, "V")], [], [], TERRITORY), today=TODAY)
    spec = next(s for s in built.specs if s.tab == "Accounts")
    live = [rules.ACCOUNTS_HEADERS[:12], ["V", "School", *[""] * 8, "Pat (director)", ""]]  # no column M yet
    row = merge_kept(spec, live)[0]
    assert (row[1], row[10], row[12]) == ("School", "Pat (director)", IN)
