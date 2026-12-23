from datetime import date

from yau_sync import rules
from yau_sync.writer import TabSpec, merge_kept, week_merge

TODAY = date(2026, 12, 22)  # a Tuesday


def ev(id_, venue="Roland Park", program="Little Medical School - Doctor", **kw):
    base = dict(id=id_, status="Active", published=True, code=f"c-{id_}", effectiveName=f"Class {id_}",
                location={"name": venue, "type": "Member Only", "address": "1 Main", "city": "Baltimore", "zipcode": "21210"},
                program={"name": program}, weekdays=[1], startTime="15:00", endTime="16:00",
                ageFrom=5, ageFromMonths=0, ageTo=9, ageToMonths=9, monthlyFee=0, upfrontFee=27000,
                registrationFee=3500, capacity=20, effectiveActiveEnrollments=9,
                startDate="2027-01-11T11:00:00.000Z", endDate="2027-05-03T11:00:00.000Z",
                dateCounts={"totalActiveDatesCount": 15})
    base.update(kw)
    return base


def reg(id_, event_id, status="ACTIVE", acct=1, pid=10, **kw):
    base = dict(id=id_, status=status, created="2026-12-10T15:00:00.000Z", updated="2026-12-15T15:00:00.000Z",
                event={"id": event_id}, participant={"id": pid, "firstName": "Kid", "birthdate": "2017-03-15"},
                account={"id": acct, "fullName": "Pat Parent", "email": "p@x.com", "phone": "410 555 0100"})
    base.update(kw)
    return base


def test_brand_and_curriculum():
    assert rules.brand("Little Veterinary School - Dog") == "Little Medical School"
    assert rules.brand("Karate Zoo") == "Amazing Athletes"
    assert rules.curriculum({"program": {"name": "Amazing Tots"}}) == ("Amazing Athletes", "Amazing Athletes Tots")
    assert rules.curriculum(None)[0] == "Unlabeled"


def test_class_formatting():
    e = ev(1)
    assert rules.price_short(e) == "$270/session ($18/class, +$35 reg fee)"
    assert rules.price_public(e) == "Session: $270.00 (15 classes per session, $18.00/class)"
    assert rules.price_short(ev(2, monthlyFee=7200, upfrontFee=None, registrationFee=3000)) == "$72/month (+$30 reg fee)"
    assert rules.time_label(e) == "3:00pm - 4:00pm"
    assert rules.time_label(e, "schedule") == "3:00-4:00 PM"
    assert rules.time_label(ev(3, startTime="09:00", endTime="15:30"), "schedule") == "9:00 AM-3:30 PM"
    assert rules.ages_label(ev(4, ageFrom=1, ageFromMonths=6, ageTo=2, ageToMonths=11)) == "1.5 to 2.92"
    assert rules.days_label([4, 5]) == "Thursdays, Fridays"
    assert rules.days_label([4, 5], plural=False) == "Thursday and Friday"
    assert rules.class_flag(e) == "Under 50% full"
    assert rules.class_flag(ev(5, capacity=None)) == "No capacity set"


def test_week_ending_is_previous_sunday():
    assert rules.week_ending(date(2026, 12, 22)) == date(2026, 12, 20)
    assert rules.week_ending(date(2026, 12, 21)) == date(2026, 12, 20)  # Monday
    assert rules.week_ending(date(2026, 12, 20)) == date(2026, 12, 13)  # Sunday reports the week before


def test_cart_category_and_recommendation():
    assert rules.cart_category(date(2026, 12, 10), date(2027, 1, 11), date(2027, 5, 3), TODAY) == rules.CAT_URGENT
    assert rules.cart_category(date(2026, 12, 10), date(2027, 3, 1), None, TODAY) == rules.CAT_UPCOMING
    assert rules.cart_category(date(2026, 1, 1), date(2027, 1, 11), None, TODAY) == rules.CAT_STALE
    assert rules.cart_category(date(2026, 12, 10), date(2026, 9, 1), date(2027, 9, 1), TODAY) == rules.CAT_ONGOING
    assert rules.cart_recommendation(rules.CAT_STALE, 0, None, TODAY).startswith("Withdraw")
    assert rules.cart_recommendation(rules.CAT_URGENT, 27000, date(2026, 12, 20), TODAY).startswith("Wait")
    assert rules.cart_recommendation(rules.CAT_URGENT, 27000, None, TODAY).startswith("Call or text")


def test_carts_skip_converted_and_payments_split_by_class():
    events = [ev(1), ev(2, program="Amazing Athletes", venue="Celebree")]
    regs = [reg(100, 1, "CREATED"), reg(101, 1, "ACTIVE"),          # converted: same child, same class
            reg(102, 2, "CREATED", pid=11)]
    orders = [{"id": 1, "lineItems": [{"amount": 3000, "lineItemEvent": {"id": 1}},
                                      {"amount": 1000, "registrationId": 102}],
               "payments": [{"created": "2026-12-16T15:00:00Z", "amount": 4000, "wasSuccessful": True, "type": "charge"},
                            {"created": "2026-12-17T15:00:00Z", "amount": 1000, "wasSuccessful": True, "type": "refund"},
                            {"created": "2026-12-17T15:00:00Z", "amount": 9999, "wasSuccessful": False, "type": "charge"}]}]
    ix = rules.Index.build(events, regs, orders, today=TODAY)
    assert [r[0] for r in rules.carts_rows(ix)] == [102]
    pays = rules.payments(ix)
    assert [p.amount for p in pays] == [40.0, -10.0]
    by_venue = rules.revenue_by_venue(pays, date(2026, 12, 14), date(2026, 12, 20))
    assert by_venue == {"Roland Park": 22.5, "Celebree": 7.5}
    wr = rules.weekly_revenue_rows(ix, pays)
    total_last_week = next(r for r in wr if r[1] == "Last week" and r[3] == "TOTAL")
    assert total_last_week[0] == "2026-12-20" and total_last_week[4] == 40.0 and "refunds 10.0" in total_last_week[8]


def test_retention_and_move_ups():
    events = [ev(1, ageTo=9, ageToMonths=9), ev(2, program="Little Medical School - Forensics", ageFrom=9,
                                                  ageFromMonths=8, ageTo=14, ageToMonths=0)]
    regs = [reg(1, 1, "CANCELED"), reg(2, 1, "ACTIVE", acct=2, pid=20,
                                       participant={"id": 20, "firstName": "Ava", "birthdate": "2017-03-15"})]
    ix = rules.Index.build(events, regs, [], today=TODAY)
    rt = rules.retention_rows(ix)
    assert [(r[1], r[9]) for r in rt] == [("Cancelled", 1)]
    mu = rules.move_ups_rows(ix)  # Ava is exactly 9y9m: "at top age", like the old sheet
    assert mu[0][0] == "Ava" and mu[0][4] == "Dec 2026 (at top age 9y.9m)"
    assert mu[0][5].endswith("[2]") and "Forensics" in mu[0][5]


def test_merge_kept_preserves_owner_columns_and_week_merge():
    spec = TabSpec("s", "Abandoned Carts", ["Registration ID", "Price", "Outreach status"],
                   [[1, "$1", ""], [2, "$2", ""]], key=["Registration ID"], keep=["Outreach status"])
    live = [["Registration ID", "Price", "Outreach status"], ["1", "$9", "Called 12/20"], ["3", "$3", "x"]]
    assert merge_kept(spec, live) == [[1, "$1", "Called 12/20"], [2, "$2", ""]]
    wk = TabSpec("s", "History", ["Week ending", "v"], [["2026-12-20", "new"]], mode="week")
    existing = [["Week ending", "v"], ["2026-12-13", "a"], ["2026-12-20", "old"]]
    assert week_merge(wk, existing) == [["2026-12-13", "a"], ["2026-12-20", "new"]]


def test_phone_format():
    assert rules.phone("4109168956") == "410 916 8956"
    assert rules.phone("+1 (410) 916-8956") == "410 916 8956"
    assert rules.phone("") == ""
