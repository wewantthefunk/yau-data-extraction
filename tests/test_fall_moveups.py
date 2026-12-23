from datetime import date

from test_rules import ev, reg

from yau_sync import fall_moveups as fm
from yau_sync import rules

MAY1 = date(2027, 5, 1)


def tots(id_, venue, top="2y.11m", **kw):
    return ev(id_, venue=venue, program="Amazing Tots", effectiveName=f"Tots-{venue}-Thursday-10:00am(1y.6m-{top})",
              ageFrom=1, ageFromMonths=6, weekdays=[4], **kw)


def kid(name, born, pid):
    return {"id": pid, "firstName": name, "birthdate": born}


def build():
    events = [
        tots(1, "Neverland", top="2y.8m"),
        ev(2, venue="Neverland", program="Amazing Athletes", ageFrom=3, ageFromMonths=0, ageTo=6, ageToMonths=0, weekdays=[4]),
        tots(3, "La Petite", ageTo=9),  # name says 2y.11m; the name wins over YAU's settings
        ev(4, venue="La Petite", program="Amazing Athletes", ageFrom=1, ageFromMonths=6, ageTo=6, ageToMonths=0, weekdays=[2]),
        ev(5, venue="La Petite", program="Amazing Athletes Sport Discovery", ageFrom=1, ageFromMonths=6, ageTo=6,
           ageToMonths=0, weekdays=[4]),
        tots(6, "Lonely Venue"),
        ev(7, venue="Lonely Venue", program="Hip Hop Dance", ageFrom=1, ageFromMonths=0, ageTo=6, ageToMonths=0),
    ]
    regs = [
        reg(1, 1, acct=1, participant=kid("Ava", "2024-10-15", 101)),               # summer, too young for AA
        reg(2, 3, status="PAUSED", acct=2, participant=kid("Ben", "2024-11-10", 102)),  # fall
        reg(3, 4, acct=2, participant=kid("Ben", "2024-11-10", 102)),               # Ben already in AA
        reg(4, 6, acct=3, participant=kid("Cal", "2024-01-01", 103)),               # already reached, no AA
        reg(5, 3, acct=4, participant=kid("Dee", "2025-06-01", 104)),               # reaches it in 2028
        reg(6, 3, status="CANCELED", acct=5, participant=kid("Eli", "2024-09-01", 105)),
        reg(7, 2, acct=6, participant=kid("Fay", "2023-01-01", 106)),               # not Tots
        reg(8, 1, acct=7, participant={"id": 108, "firstName": "Gus", "birthdate": None}),
    ]
    return rules.Index.build(events, regs, [], today=MAY1)


def test_target_year_rolls_over_after_august():
    assert fm.target_year(date(2027, 5, 1)) == 2027
    assert fm.target_year(date(2027, 8, 31)) == 2027
    assert fm.target_year(date(2026, 12, 23)) == 2027


def test_top_age_from_name_code_or_settings():
    assert fm.top_age(tots(1, "X", top="2y.8m")) == (32, "")
    assert fm.top_age(ev(2, effectiveName="Tots class", label="", code="tots-x-tuesday-1-y-6-m-2-y-8-m")) == (32, "")
    months, flag = fm.top_age(ev(3, effectiveName="Tots class", label="", code="tots", ageTo=2, ageToMonths=11))
    assert months == 35 and "YAU age settings" in flag


def test_fall_moveup_rows():
    rows = fm.rows(build(), 2027)
    by = {r[1]: r for r in rows}
    assert list(by) == ["Cal", "Ava", "Ben", "Gus"]  # summer (by date), fall, then check
    assert len(rows[0]) == len(fm.HEADERS)

    ava = by["Ava"]
    assert ava[0] == fm.GROUP_SUMMER and ava[3] == "Jun 2027" and ava[2] == "2y+6m"
    assert "[2]" in ava[6] and "minimum age (3y.0m) until Oct 2027" in ava[11]

    ben = by["Ben"]
    assert ben[0] == fm.GROUP_FALL and ben[3] == "Oct 2027" and ben[10] == "Paused"
    assert "[4]" in ben[6]  # core Amazing Athletes before Sport Discovery, even on another weekday
    assert "Already registered for AA" in ben[11]
    assert ben[7:10] == ["Pat Parent", "p@x.com", "410 555 0100"]

    cal = by["Cal"]
    assert cal[0] == fm.GROUP_SUMMER and cal[3] == "Dec 2026 (already reached)"
    assert cal[6] == "" and fm.NO_AA in cal[11]  # Hip Hop Dance doesn't count as AA

    assert by["Gus"][0] == fm.GROUP_CHECK and "No birthdate" in by["Gus"][11]

    headline, key = fm.summary(rows, 2027)
    assert headline.startswith("Fall move-ups 2027: 4 Tots children - 2 already due/summer, 1 fall, 1 need a birthdate")
    assert key.startswith("1 with no AA class at their venue; 1 too young")
