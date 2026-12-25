"""Turn a YAU snapshot into the rows of each Google Sheets tab.

Pure functions: no network, no Sheets. Every rule the old Chrome agents applied
by judgment is written here as a fixed rule, agreed with the owners 2026-12-22:

* Money from YAU is in cents; the sheets show dollars.
* Brand: Little Medical School and Little Veterinary School programs are
  "Little Medical School"; everything else is "Amazing Athletes".
* Abandoned-cart Recommendation and Move-ups Suggested next class follow the
  rules below. Retention Reason and Abandoned-cart Reminder history are left
  blank (the writer keeps whatever the owners typed).
* Dates are Eastern time.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
REGISTRATION_URL = "https://registration.youthathletesunited.com/events/"
NET_FACTOR = 0.96  # card/processing fees, as in the old Weekly Revenue task

DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
DAY_ABBR = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

RETENTION_WINDOW_DAYS = 45
MOVE_UP_WINDOW_DAYS = 60
CART_URGENT_DAYS = 45
CART_STALE_DAYS = 90
REVENUE_WINDOW_DAYS = 90

ACTIVE_LIKE = {"ACTIVE", "PAUSED", "CREATED"}


# --------------------------------------------------------------------------- helpers
def cents(v: Any) -> float:
    return round((v or 0) / 100, 2)


def money(dollars: float, always_cents: bool = False) -> str:
    if not always_cents and float(dollars).is_integer():
        return f"${int(dollars):,}"
    return f"${dollars:,.2f}"


def et_date(iso: str | None) -> date | None:
    if not iso:
        return None
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ET).date()


def today_et() -> date:
    return datetime.now(ET).date()


def brand(program: str | None) -> str:
    p = program or ""
    return "Little Medical School" if p.startswith(("Little Medical School", "Little Veterinary School")) else "Amazing Athletes"


def months_between(born: date, on: date) -> int:
    m = (on.year - born.year) * 12 + (on.month - born.month)
    return m - 1 if on.day < born.day else m


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    day = min(d.day, [31, 29 if (d.year + y) % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m])
    return date(d.year + y, m + 1, day)


def ym(months: int) -> str:
    return f"{months // 12}y.{months % 12}m"


def years_label(years: int, months: int) -> str:
    v = round(years + months / 12, 2)
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def clock(hhmm: str | None) -> tuple[int, int] | None:
    if not hhmm or ":" not in hhmm:
        return None
    h, m = hhmm.split(":")[:2]
    return int(h), int(m)


def fmt_clock(hm: tuple[int, int], suffix: bool = True, upper: bool = False) -> str:
    h, m = hm
    ampm = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    s = f"{h12}:{m:02d}"
    if suffix:
        s += (" " + ampm.upper()) if upper else ampm
    return s


def iso(d: date | None) -> str:
    return d.isoformat() if d else ""


# --------------------------------------------------------------------------- snapshot index
@dataclass
class Index:
    events: dict[int, dict]
    registrations: list[dict]
    regs_by_id: dict[int, dict]
    orders: list[dict]
    today: date
    regs_by_account: dict[Any, list[dict]] = field(default_factory=dict)
    territory: dict = field(default_factory=dict)  # see export.fetch_territory

    @classmethod
    def build(cls, events: list[dict], registrations: list[dict], orders: list[dict], today: date | None = None,
              territory: dict | None = None) -> "Index":
        by_acct: dict[Any, list[dict]] = defaultdict(list)
        for r in registrations:
            by_acct[(r.get("account") or {}).get("id")].append(r)
        return cls(
            events={e["id"]: e for e in events},
            registrations=registrations,
            regs_by_id={r["id"]: r for r in registrations},
            orders=orders,
            today=today or today_et(),
            regs_by_account=dict(by_acct),
            territory=territory or {},
        )

    def event_of(self, reg: dict) -> dict:
        eid = (reg.get("event") or {}).get("id")
        return self.events.get(eid) or reg.get("event") or {}

    def active_classes(self) -> list[dict]:
        return [e for e in self.events.values() if e.get("status") == "Active"]


def venue(ev: dict) -> str:
    return (ev.get("location") or {}).get("name") or ev.get("effectiveLocationName") or ""


def program(ev: dict) -> str:
    return (ev.get("program") or {}).get("name") or ""


def parent_name(reg: dict) -> str:
    a = reg.get("account") or {}
    return a.get("fullName") or " ".join(x for x in (a.get("firstName"), a.get("lastName")) if x)


def phone(raw: str | None) -> str:
    """'4109168956' or '+1 (410) 916-8956' -> '410 916 8956', as the sheets show it."""
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return f"{digits[:3]} {digits[3:6]} {digits[6:]}" if len(digits) == 10 else (raw or "")


def contact_cols(reg: dict) -> list[str]:
    a = reg.get("account") or {}
    return [parent_name(reg), a.get("email") or "", phone(a.get("phone"))]


def child_first(reg: dict) -> str:
    return (reg.get("participant") or {}).get("firstName") or ""


# --------------------------------------------------------------------------- class formatting
def days_label(weekdays: list[int] | None, plural: bool = True) -> str:
    wd = sorted(weekdays or [])
    if not wd:
        return ""
    if wd == [1, 2, 3, 4, 5]:
        return "Mon-Fri" if plural else "Monday to Friday"
    if wd == [1, 2, 3, 4, 5, 6]:
        return "Mon-Sat" if plural else "Monday to Saturday"
    names = [DAY_NAMES[d] + ("s" if plural else "") for d in wd]
    return ", ".join(names) if plural else " and ".join(names)


def time_label(ev: dict, style: str = "classes") -> str:
    s, e = clock(ev.get("startTime")), clock(ev.get("endTime"))
    if not s or not e or s == e:
        return ""
    if style == "classes":
        return f"{fmt_clock(s)} - {fmt_clock(e)}"
    same = (s[0] < 12) == (e[0] < 12)
    return f"{fmt_clock(s, suffix=not same, upper=True)}-{fmt_clock(e, upper=True)}"


def ages_label(ev: dict) -> str:
    return f"{years_label(ev.get('ageFrom') or 0, ev.get('ageFromMonths') or 0)} to " \
           f"{years_label(ev.get('ageTo') or 0, ev.get('ageToMonths') or 0)}"


def age_months(ev: dict, end: str) -> int:
    return (ev.get(f"age{end}") or 0) * 12 + (ev.get(f"age{end}Months") or 0)


def session_count(ev: dict) -> int:
    return ((ev.get("dateCounts") or {}).get("totalActiveDatesCount")) or 0


def price_short(ev: dict) -> str:
    """Sales Data > Classes: '$72/month (+$30 reg fee)', '$270/session ($18/class, +$35 reg fee)'."""
    monthly, upfront, reg = cents(ev.get("monthlyFee")), cents(ev.get("upfrontFee")), cents(ev.get("registrationFee"))
    reg_s = f"+{money(reg)} reg fee" if reg else ""
    if monthly:
        return f"{money(monthly)}/month" + (f" ({reg_s})" if reg_s else "")
    if upfront:
        n = session_count(ev)
        if n == 1:
            return f"{money(upfront)}/class" + (f" ({reg_s})" if reg_s else "")
        extra = [f"{money(round(upfront / n, 2))}/class"] if n else []
        extra += [reg_s] if reg_s else []
        return f"{money(upfront)}/session" + (f" ({', '.join(extra)})" if extra else "")
    return f"{money(reg)} reg fee (tuition not shown)" if reg else ""


def price_public(ev: dict) -> str:
    """Class Schedule: 'Monthly: $72/month', 'Session: $180.00 (10 classes per session, $18.00/class)'."""
    if ev.get("isHidePricingOnSearch"):
        return "Not listed online"
    monthly, upfront = cents(ev.get("monthlyFee")), cents(ev.get("upfrontFee"))
    if monthly:
        return f"Monthly: {money(monthly)}/month"
    if upfront:
        n = session_count(ev)
        if n:
            per = money(round(upfront / n, 2), always_cents=True)
            return f"Session: {money(upfront, True)} ({n} class{'es' if n != 1 else ''} per session, {per}/class)"
        return f"Session: {money(upfront, True)}"
    return "Not listed online"


def enrolled(ev: dict) -> int:
    return ev.get("effectiveActiveEnrollments") or ev.get("activeEnrollments") or 0


def pct_full(ev: dict) -> int | str:
    cap = ev.get("capacity")
    return round(100 * enrolled(ev) / cap) if cap else ""


def class_flag(ev: dict) -> str:
    if not ev.get("capacity"):
        return "No capacity set"
    p = pct_full(ev)
    if p >= 100:
        return "Full"
    if p < 50:
        return "Under 50% full"
    return ""


def short_class(ev: dict) -> str:
    """'Little Medical School - Forensics, Mon 3:00-4:00pm (ages 9.67-14) [162184431]'."""
    days = "/".join(DAY_ABBR[d] for d in sorted(ev.get("weekdays") or []))
    s, e = clock(ev.get("startTime")), clock(ev.get("endTime"))
    t = f" {fmt_clock(s, suffix=False)}-{fmt_clock(e)}" if s and e and s != e else ""
    ages = ages_label(ev).replace(" to ", "-")
    return f"{program(ev)}, {days}{t} (ages {ages}) [{ev['id']}]"


# --------------------------------------------------------------------------- territory
IN_TERRITORY = "In territory"
OUT_OF_TERRITORY = "Out of territory (OOT)"
UNKNOWN_TERRITORY = "Unknown"


def territory_status(ix: Index, ev: dict) -> tuple[str, str]:
    """(status, reason) of one class, by the same steps the YAU admin uses (read 2026-12-24).

    YAU keeps territory per location AND brand (franchisorId), so two classes at one venue can differ:
    1. a mark set by hand on the location for the class's brand wins, in or out;
    2. else the location is in if its zip code is on the brand's territory list;
    3. else it is out if the franchise has a default territory to book such locations to;
    4. else YAU has no status for it.
    """
    loc = ev.get("location") or {}
    fid = str((ev.get("program") or {}).get("franchisorId"))
    zipc = str(loc.get("zipcode") or "")
    terrs = {str(t["id"]): t for t in ix.territory.get("territories") or [] if str(t.get("franchisorId")) == fid}
    mark = next((o for o in loc.get("locationTerritoryOverrides") or [] if str(o.get("franchisorId")) == fid), None)
    if mark and str(mark.get("territoryId")) in terrs:
        return (OUT_OF_TERRITORY if mark.get("outOfTerritory") else IN_TERRITORY), "marked in YAU"
    if zipc and any(zipc == str(z) for t in terrs.values() for z in t.get("zipcodes") or []):
        return IN_TERRITORY, f"zip {zipc} is in the territory"
    if loc and str((ix.territory.get("defaults") or {}).get(fid)) in terrs:
        return OUT_OF_TERRITORY, f"automatic: zip {zipc or '(none)'} is not in the territory"
    return UNKNOWN_TERRITORY, "no territory status in YAU"


def venue_territory(ix: Index) -> dict[str, tuple[str, str]]:
    """Venue -> (status, note). Uses its active classes, or its past ones if none are active.
    Any OOT class makes the venue OOT. The note gives the reason per brand, and says when classes disagree."""
    by_venue: dict[str, list[dict]] = defaultdict(list)
    for ev in ix.events.values():
        by_venue[venue(ev)].append(ev)
    out = {}
    for v, evs in by_venue.items():
        evs = [e for e in evs if e.get("status") == "Active"] or evs
        found = sorted({(brand(program(e)), *territory_status(ix, e)) for e in evs})
        statuses = {s for _, s, _ in found}
        status = OUT_OF_TERRITORY if OUT_OF_TERRITORY in statuses else \
            IN_TERRITORY if statuses == {IN_TERRITORY} else UNKNOWN_TERRITORY
        note = "" if status == IN_TERRITORY else "; ".join(f"{b}: {s} - {why}" for b, s, why in found)
        out[v] = (status, ("Classes disagree. " if len(statuses) > 1 else "") + note)
    return out


# --------------------------------------------------------------------------- tabs
CLASSES_HEADERS = ["Class ID", "Venue", "Brand", "Program", "Day(s)", "Time", "Ages", "Start date",
                   "End date", "Price", "Enrolled", "Capacity", "% full", "Flag", "Territory status"]


def classes_rows(ix: Index) -> list[list]:
    rows = []
    for ev in sorted(ix.active_classes(), key=lambda e: (venue(e), program(e), e["id"])):
        start, end = et_date(ev.get("startDate")), et_date(ev.get("endDate"))
        rows.append([ev["id"], venue(ev), brand(program(ev)), program(ev), days_label(ev.get("weekdays")),
                     time_label(ev), ages_label(ev), start.strftime("%m/%d/%Y") if start else "",
                     end.strftime("%m/%d/%Y") if end else "", price_short(ev), enrolled(ev),
                     ev.get("capacity") or "", pct_full(ev), class_flag(ev), territory_status(ix, ev)[0]])
    return rows


SCHEDULE_HEADERS = ["Brand", "Program", "Center", "Setting", "Who can enroll", "Street address", "City", "Zip",
                    "Day(s)", "Time", "Ages (years)", "Start date", "End date", "Price", "Registration fee",
                    "Spots left", "Registration link", "Class ID", "Notes"]


def schedule_rows(ix: Index) -> list[list]:
    """Published, active classes. Setting / Who can enroll / Notes are kept from the sheet by the writer;
    for a brand-new Open Enrollment venue they default to Community program / Open to the public."""
    rows = []
    for ev in sorted((e for e in ix.active_classes() if e.get("published")),
                     key=lambda e: (brand(program(e)), venue(e), program(e), e["id"])):
        loc = ev.get("location") or {}
        open_enr = loc.get("type") == "Open Enrollment"
        start, end = et_date(ev.get("startDate")), et_date(ev.get("endDate"))
        cap = ev.get("capacity")
        spots = f"{max(cap - enrolled(ev), 0)} of {cap}" if cap else "No limit set"
        reg = cents(ev.get("registrationFee"))
        rows.append([brand(program(ev)), program(ev), venue(ev),
                     "Community program" if open_enr else "", "Open to the public" if open_enr else "",
                     loc.get("address") or "", loc.get("city") or "", loc.get("zipcode") or "",
                     days_label(ev.get("weekdays"), plural=False), time_label(ev, "schedule"), ages_label(ev),
                     start.strftime("%b %-d, %Y") if start else "", end.strftime("%b %-d, %Y") if end else "",
                     price_public(ev), money(reg, True) if reg else "", spots,
                     REGISTRATION_URL + (ev.get("code") or ""), ev["id"], ""])
    return rows


# ---- payments / revenue -----------------------------------------------------
@dataclass
class Payment:
    day: date
    amount: float          # dollars; refunds negative
    shares: list[tuple[dict | None, float]]  # (event or None, fraction of the order)


def order_shares(ix: Index, order: dict) -> list[tuple[dict | None, float]]:
    """Split an order across the classes on its lines, by line amount."""
    weights: dict[Any, float] = defaultdict(float)
    for li in order.get("lineItems") or []:
        amt = li.get("netAmount") if li.get("netAmount") is not None else li.get("amount")
        if not amt or amt <= 0:
            continue
        eid = (li.get("lineItemEvent") or {}).get("id")
        if not eid and li.get("registrationId") in ix.regs_by_id:
            eid = (ix.regs_by_id[li["registrationId"]].get("event") or {}).get("id")
        weights[eid if eid in ix.events else None] += amt
    total = sum(weights.values())
    if not total:
        return [(None, 1.0)]
    return [(ix.events.get(k) if k else None, w / total) for k, w in weights.items()]


def payments(ix: Index) -> list[Payment]:
    out = []
    for o in ix.orders:
        shares = None
        for p in o.get("payments") or []:
            if not p.get("wasSuccessful") or not p.get("created"):
                continue
            kind = (p.get("type") or "").lower()
            sign = -1 if "refund" in kind else 1 if kind in ("charge", "") or "charge" in kind else 0
            if not sign:
                continue
            shares = shares or order_shares(ix, o)
            out.append(Payment(et_date(p["created"]), sign * abs(cents(p.get("amount"))), shares))
    return out


def revenue_by_venue(pays: Iterable[Payment], start: date, end: date) -> dict[str, float]:
    tot: dict[str, float] = defaultdict(float)
    for p in pays:
        if start <= p.day <= end:
            for ev, frac in p.shares:
                if ev:
                    tot[venue(ev)] += p.amount * frac
    return tot


CURRICULA = [  # (brand, curriculum) rows the Weekly Revenue tab always shows, in order
    ("Amazing Athletes", "Amazing Athletes"), ("Amazing Athletes", "Amazing Athletes Tots"),
    ("Amazing Athletes", "Karate Zoo"), ("Amazing Athletes", "Hip Hop Dance"),
    ("Amazing Athletes", "Amazing Athletes P.E."), ("Amazing Athletes", "Sports Discovery"),
    ("Little Medical School", "Little Medical School"), ("Little Medical School", "Little Vet School"),
    ("Unlabeled", "Unlabeled (B2B / no class)"),
]


def curriculum(ev: dict | None) -> tuple[str, str]:
    if not ev:
        return CURRICULA[-1]
    p = program(ev)
    if p.startswith("Little Medical School"):
        return ("Little Medical School", "Little Medical School")
    if p.startswith("Little Veterinary School"):
        return ("Little Medical School", "Little Vet School")
    if p == "Amazing Tots":
        return ("Amazing Athletes", "Amazing Athletes Tots")
    if p == "Amazing Athletes Sport Discovery":
        return ("Amazing Athletes", "Sports Discovery")
    return ("Amazing Athletes", p or "Amazing Athletes")


def week_ending(today: date) -> date:
    """The most recent Sunday before today (a Monday run reports the week that just ended)."""
    return today - timedelta(days=(today.weekday() + 1) % 7 or 7)


WEEKLY_REVENUE_HEADERS = ["Week ending", "Scope (Last week / MTD / YTD)", "Brand", "Curriculum", "Gross paid",
                          "Est. net (x0.96)", "Share of scope %", "Dashboard Revenue YTD (YAU)", "Notes"]


def weekly_revenue_rows(ix: Index, pays: list[Payment] | None = None) -> list[list]:
    pays = pays if pays is not None else payments(ix)
    we = week_ending(ix.today)
    scopes = [("Last week", we - timedelta(days=6)), ("MTD", we.replace(day=1)), ("YTD", we.replace(month=1, day=1))]
    rows = []
    for scope, start in scopes:
        gross: dict[tuple[str, str], float] = defaultdict(float)
        refunds = 0.0
        for p in pays:
            if not start <= p.day <= we:
                continue
            if p.amount < 0:
                refunds += -p.amount
                continue
            for ev, frac in p.shares:
                gross[curriculum(ev)] += p.amount * frac
        keys = CURRICULA[:-1] + sorted(k for k in gross if k not in CURRICULA) + CURRICULA[-1:]
        total = sum(gross.values())
        for k in keys:
            g = round(gross.get(k, 0.0), 2)
            rows.append([iso(we), scope, k[0], k[1], g, round(g * NET_FACTOR, 2),
                         round(100 * g / total, 1) if total else 0, "", ""])
        by_brand: dict[str, float] = defaultdict(float)
        for (b, _), g in gross.items():
            by_brand[b] += g
        split = ", ".join(f"{b} {round(v, 2)} ({round(100 * v / total, 1) if total else 0}%)"
                          for b, v in sorted(by_brand.items(), key=lambda kv: -kv[1]))
        note = f"{start.isoformat()} to {we.isoformat()}; brand split: {split}"
        if refunds:
            note += f"; refunds {round(refunds, 2)}"
        rows.append([iso(we), scope, "All", "TOTAL", round(total, 2), round(total * NET_FACTOR, 2),
                     100 if total else 0, "", note])
    return rows


# ---- venues -----------------------------------------------------------------
ACCOUNTS_HEADERS = ["Venue", "Type", "Brands", "Programs", "Active enrollments", "Capacity", "% full",
                    "Revenue last 90 days", "Revenue prior 90 days", "Trend", "Main contact", "Last updated",
                    # Agents read A:L by position: only ever add columns after these.
                    "Territory status", "Territory note"]


def trend(now: float, before: float) -> str:
    if not before:
        return "New" if now else ""
    change = (now - before) / before
    return "Up" if change > 0.05 else "Down" if change < -0.05 else "Flat"


def venue_stats(ix: Index) -> dict[str, dict]:
    stats: dict[str, dict] = defaultdict(lambda: {"brands": set(), "programs": set(), "enrolled": 0, "caps": []})
    for ev in ix.active_classes():
        s = stats[venue(ev)]
        s["brands"].add(brand(program(ev)))
        s["programs"].add(program(ev))
        s["enrolled"] += enrolled(ev)
        s["caps"].append(ev.get("capacity"))
    return stats


def accounts_rows(ix: Index, pays: list[Payment] | None = None) -> list[list]:
    pays = pays if pays is not None else payments(ix)
    t = ix.today
    last = revenue_by_venue(pays, t - timedelta(days=REVENUE_WINDOW_DAYS), t)
    prior = revenue_by_venue(pays, t - timedelta(days=2 * REVENUE_WINDOW_DAYS), t - timedelta(days=REVENUE_WINDOW_DAYS + 1))
    stats = venue_stats(ix)
    territory = venue_territory(ix)
    venues = set(stats) | {v for v, amt in last.items() if amt} | {v for v, amt in prior.items() if amt}
    rows = []
    for v in sorted(venues):
        s = stats.get(v, {"brands": set(), "programs": set(), "enrolled": 0, "caps": []})
        cap = sum(s["caps"]) if s["caps"] and all(s["caps"]) else ""
        a, b = round(last.get(v, 0.0), 2), round(prior.get(v, 0.0), 2)
        rows.append([v, "", ", ".join(sorted(s["brands"])), ", ".join(sorted(s["programs"])), s["enrolled"], cap,
                     round(100 * s["enrolled"] / cap) if cap else "", a, b, trend(a, b), "", iso(t),
                     *territory.get(v, (UNKNOWN_TERRITORY, "no classes found"))])
    return rows


HISTORY_HEADERS = ["Week ending", "Venue", "Active enrollments", "Capacity", "% full", "Revenue this week",
                   "Revenue last 90 days", "Cancellations this week"]


def history_rows(ix: Index, pays: list[Payment] | None = None) -> list[list]:
    pays = pays if pays is not None else payments(ix)
    we = week_ending(ix.today)
    week = revenue_by_venue(pays, we - timedelta(days=6), we)
    last90 = revenue_by_venue(pays, we - timedelta(days=REVENUE_WINDOW_DAYS - 1), we)
    cancels: dict[str, int] = defaultdict(int)
    for r in ix.registrations:
        d = et_date(r.get("updated"))
        if r.get("status") in ("CANCELED", "WITHDRAWN") and d and we - timedelta(days=6) <= d <= we:
            cancels[venue(ix.event_of(r))] += 1
    stats = venue_stats(ix)
    rows = []
    for v in sorted(set(stats) | {k for k, x in last90.items() if x}):
        s = stats.get(v, {"enrolled": 0, "caps": []})
        cap = sum(s["caps"]) if s["caps"] and all(s["caps"]) else ""
        rows.append([iso(we), v, s["enrolled"], cap, round(100 * s["enrolled"] / cap) if cap else "",
                     round(week.get(v, 0.0), 2), round(last90.get(v, 0.0), 2), cancels.get(v, 0)])
    return rows


# ---- people -----------------------------------------------------------------
RETENTION_HEADERS = ["Date", "Type (Cancelled / Paused / Failed payment / Session ended, not re-enrolled)",
                     "Child first name", "Parent name", "Parent email", "Parent phone", "Venue", "Class",
                     "Reason (if known)", "Registration ID", "Outreach status", "Last updated"]
_STATUS_TYPE = {"CANCELED": "Cancelled", "WITHDRAWN": "Withdrawn", "PAUSED": "Paused"}


def _still_enrolled(ix: Index, reg: dict) -> bool:
    """Same child has another active, paused or in-cart registration."""
    pid = (reg.get("participant") or {}).get("id")
    for other in ix.regs_by_account.get((reg.get("account") or {}).get("id"), []):
        if other["id"] != reg["id"] and other.get("status") in ACTIVE_LIKE and \
                (other.get("participant") or {}).get("id") == pid:
            return True
    return False


def retention_rows(ix: Index) -> list[list]:
    since = ix.today - timedelta(days=RETENTION_WINDOW_DAYS)
    cases: list[tuple[date, str, dict]] = []
    for r in ix.registrations:
        st = r.get("status")
        d = et_date(r.get("updated"))
        if st in _STATUS_TYPE and d and d >= since:
            cases.append((d, _STATUS_TYPE[st], r))
        elif st == "COMPLETED":
            end = et_date(ix.event_of(r).get("endDate"))
            if end and since <= end <= ix.today and not _still_enrolled(ix, r):
                cases.append((end, "Session ended, not re-enrolled", r))
    for o in ix.orders:
        bill = et_date(o.get("billDate")) or et_date(o.get("created"))
        if not bill or not since <= bill <= ix.today:
            continue
        if o.get("status") == "MERCHANT_ACTION_FAILURE":
            kind = "Failed payment"
        elif o.get("orderType") == "INVOICED" and o.get("status") == "PENDING" and (o.get("balance") or 0) > 0 \
                and bill < ix.today:
            kind = "Unpaid invoice"
        else:
            continue
        reg_ids = {li.get("registrationId") for li in o.get("lineItems") or [] if li.get("registrationId")}
        for rid in sorted(reg_ids) or [None]:
            r = ix.regs_by_id.get(rid)
            if r is None:  # fall back to any registration on the account, for contact details
                r = next(iter(ix.regs_by_account.get((o.get("account") or {}).get("id"), [])), None)
            if r is not None:
                cases.append((bill, kind, r))
    seen = set()
    rows = []
    for d, kind, r in sorted(cases, key=lambda c: (c[0], c[2]["id"]), reverse=True):
        if (r["id"], kind) in seen:
            continue
        seen.add((r["id"], kind))
        ev = ix.event_of(r)
        rows.append([iso(d), kind, child_first(r), *contact_cols(r), venue(ev),
                     ev.get("effectiveName") or ev.get("label") or "", "", r["id"], "", iso(ix.today)])
    return rows


MOVE_UPS_HEADERS = ["Child first name", "Age now", "Venue", "Current class", "Ages out (approx. month)",
                    "Suggested next class (same venue)", "Parent name", "Parent email", "Parent phone",
                    "Registration ID", "Last updated"]


def suggest_next(ix: Index, current: dict, age_at_out: int) -> str:
    """Active class at the same venue whose age range covers the child once they age out.
    Same brand first, then the youngest such class."""
    v, b = venue(current), brand(program(current))
    fits = [e for e in ix.active_classes()
            if e["id"] != current["id"] and venue(e) == v
            and age_months(e, "From") <= age_at_out < age_months(e, "To")]
    if not fits:
        top = max((age_months(e, "To") for e in ix.active_classes() if brand(program(e)) == b), default=0)
        return f"None - top of {'LMS' if b == 'Little Medical School' else 'AA'} age range" \
            if age_months(current, "To") >= top else "None at this venue"
    fits.sort(key=lambda e: (brand(program(e)) != b, age_months(e, "From"), e["id"]))
    return short_class(fits[0])


def move_ups_rows(ix: Index) -> list[list]:
    horizon = ix.today + timedelta(days=MOVE_UP_WINDOW_DAYS)
    rows = []
    for r in ix.registrations:
        if r.get("status") != "ACTIVE":
            continue
        born = (r.get("participant") or {}).get("birthdate")
        ev = ix.event_of(r)
        top = age_months(ev, "To")
        if not born or not top:
            continue
        born_d = date.fromisoformat(born[:10])
        age_now = months_between(born_d, ix.today)
        out_on = add_months(born_d, top)
        if out_on > horizon:
            continue
        if age_now > top:
            out_label = f"Already over top age ({ym(top)})"
        else:
            out_label = f"{out_on.strftime('%b %Y')} (at top age {ym(top)})"
        rows.append([child_first(r), f"{age_now // 12}y+{age_now % 12}m", venue(ev),
                     ev.get("effectiveName") or ev.get("label") or "", out_label,
                     suggest_next(ix, ev, max(age_now, top)), *contact_cols(r), r["id"], iso(ix.today)])
    rows.sort(key=lambda row: (row[2], row[0]))
    return rows


CARTS_HEADERS = ["Registration ID", "Cart created", "Child first name", "Parent name", "Parent email",
                 "Parent phone", "Venue", "Program", "Class start", "Class end", "Price", "Category",
                 "Recommendation", "Outreach status", "Last reminder sent", "Last updated",
                 "Reminder history (from YAU Notifications History)"]
CAT_URGENT = f"Urgent - starts within {CART_URGENT_DAYS} days"
CAT_UPCOMING = f"Upcoming - starts in more than {CART_URGENT_DAYS} days"
CAT_ONGOING = "Ongoing"
CAT_STALE = f"Stale - class already ended or cart older than {CART_STALE_DAYS} days"


def cart_category(created: date | None, start: date | None, end: date | None, today: date) -> str:
    if (end and end < today) or (created and (today - created).days > CART_STALE_DAYS):
        return CAT_STALE
    if start and start > today:
        return CAT_URGENT if (start - today).days <= CART_URGENT_DAYS else CAT_UPCOMING
    return CAT_ONGOING


def cart_recommendation(category: str, price_cents: int, last_reminder: date | None, today: date) -> str:
    """Fixed rules (owners, 2026-12-22). The writer re-applies this after merging Last reminder sent."""
    if category == CAT_STALE and not price_cents:
        return "Withdraw cart - stale $0 placeholder"
    if last_reminder and (today - last_reminder).days <= 7:
        return "Wait - reminder sent within 7 days"
    if category == CAT_URGENT:
        return "Call or text - class starts soon"
    if category == CAT_STALE:
        return "Send a last reminder; withdraw cart if no checkout in 7 days"
    return "Send a reminder email"


def cart_price(ev: dict) -> tuple[str, int]:
    if ev.get("monthlyFee"):
        return f"{money(cents(ev['monthlyFee']), True)}/month", ev["monthlyFee"]
    if ev.get("upfrontFee"):
        return money(cents(ev["upfrontFee"]), True), ev["upfrontFee"]
    return "$0.00/month", 0


def _converted(ix: Index, reg: dict) -> bool:
    """Same child already has a live registration for the same class."""
    pid = (reg.get("participant") or {}).get("id")
    eid = (reg.get("event") or {}).get("id")
    return any(o["id"] != reg["id"] and o.get("status") in ("ACTIVE", "PAUSED", "COMPLETED")
               and (o.get("participant") or {}).get("id") == pid and (o.get("event") or {}).get("id") == eid
               for o in ix.regs_by_account.get((reg.get("account") or {}).get("id"), []))


def carts_rows(ix: Index) -> list[list]:
    rows = []
    for r in ix.registrations:
        if r.get("status") != "CREATED" or _converted(ix, r):
            continue
        ev = ix.event_of(r)
        created = et_date(r.get("created"))
        start, end = et_date(ev.get("startDate")), et_date(ev.get("endDate"))
        cat = cart_category(created, start, end, ix.today)
        price, price_c = cart_price(ev)
        rows.append([r["id"], iso(created), child_first(r), *contact_cols(r), venue(ev), program(ev),
                     iso(start), iso(end), price, cat, cart_recommendation(cat, price_c, None, ix.today),
                     "", "", iso(ix.today), ""])
    rows.sort(key=lambda row: (row[11] != CAT_URGENT, row[11] == CAT_STALE, row[1]), reverse=False)
    return rows


def recompute_cart_recommendations(rows: list[list], today: date) -> None:
    """After the writer merged 'Last reminder sent' from the sheet, refresh Recommendation."""
    for row in rows:
        try:
            last = date.fromisoformat(str(row[14])[:10]) if row[14] else None
        except ValueError:
            last = None
        price_c = int(round(float(str(row[10]).replace("$", "").replace(",", "").split("/")[0] or 0) * 100))
        row[12] = cart_recommendation(row[11], price_c, last, today)
