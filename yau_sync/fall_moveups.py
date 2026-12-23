"""Yearly "fall move-up" list: Tots children who reach their class's top age by December 31.

Runs on demand (`yau fall-moveups`) and every May 1 from cron. Writes the
"Fall Move-ups" tab in Sales Data - YAU Export and adds an OK or Failed line
to the Chief of Staff Log. Pure rules here; no network.

Rules
* Children: registrations with status ACTIVE or PAUSED in an "Amazing Tots" class.
* Top age: from the class name or code, e.g. "(1y.6m-2y.8m)" -> 2y.8m. If the name
  has no range, YAU's age settings are used and the row is flagged.
* The child reaches the top age on birthdate + top age (in months).
* Year: the coming fall. Up to Aug 31 that is this year; from Sep 1 it is next
  year (anyone already past their top age then lands in "Already due / summer").
* Groups: reaches it by Aug 31 -> "Already due / summer"; Sep 1 to Dec 31 -> "Fall";
  later -> not listed.
* Suggested AA class: an active class at the same venue whose program starts with
  "Amazing Athletes" (not Tots, Hip Hop Dance or Karate Zoo) and whose age range
  covers the child the month after they reach the Tots top age. The core
  "Amazing Athletes" program first, then a class on the same weekday, then the
  youngest. If the venue's AA classes start older than the child, the youngest is
  suggested and flagged with the month the child is old enough.
"""

from __future__ import annotations

import re
from datetime import date

from .rules import (Index, add_months, age_months, contact_cols, child_first, months_between, program,
                    short_class, venue, ym)

TAB = "Fall Move-ups"
HEADERS = ["Group", "Child first name", "Age now", "Approx. move-up month", "Venue", "Current Tots class",
           "Suggested AA class", "Parent name", "Parent email", "Parent phone", "Status", "Flags"]

GROUP_SUMMER = "Already due / summer"
GROUP_FALL = "Fall"
GROUP_CHECK = "Check - no birthdate"
GROUP_ORDER = {GROUP_SUMMER: 0, GROUP_FALL: 1, GROUP_CHECK: 2}

TOTS_PROGRAM = "Amazing Tots"
STATUSES = {"ACTIVE": "Active", "PAUSED": "Paused"}
NO_AA = "No AA class at this venue"

_NAME_RANGE = re.compile(r"\(\s*(\d+)\s*y\.?\s*(\d+)\s*m\s*-\s*(\d+)\s*y\.?\s*(\d+)\s*m\s*\)", re.I)
_CODE_RANGE = re.compile(r"(\d+)-y-(\d+)-m-(\d+)-y-(\d+)-m(?:-|$)")


def target_year(today: date) -> int:
    return today.year if today <= date(today.year, 8, 31) else today.year + 1


def is_tots(ev: dict) -> bool:
    return program(ev) == TOTS_PROGRAM


def is_aa(ev: dict) -> bool:
    return program(ev).startswith("Amazing Athletes")


def top_age(ev: dict) -> tuple[int | None, str]:
    """(top age in months, flag). Name first, then code, then YAU's age settings."""
    for text in (ev.get("effectiveName"), ev.get("label")):
        m = _NAME_RANGE.search(text or "")
        if m:
            return int(m[3]) * 12 + int(m[4]), ""
    m = _CODE_RANGE.search(ev.get("code") or "")
    if m:
        return int(m[3]) * 12 + int(m[4]), ""
    months = age_months(ev, "To")
    if months:
        return months, "Top age not in class name; used YAU age settings"
    return None, "Top age not found in class name or YAU settings"


def suggest_aa(ix: Index, tots: dict, age_at_move: int, born: date) -> tuple[str, str]:
    """(suggested class, flag)."""
    v = venue(tots)
    days = set(tots.get("weekdays") or [])
    aa = [e for e in ix.active_classes() if is_aa(e) and venue(e) == v]
    if not aa:
        return "", NO_AA

    def rank(e: dict) -> tuple:
        return (program(e) != "Amazing Athletes", not (days & set(e.get("weekdays") or [])),
                age_months(e, "From"), e["id"])

    fits = sorted((e for e in aa if age_months(e, "From") <= age_at_move < age_months(e, "To")), key=rank)
    if fits:
        return short_class(fits[0]), ""
    later = sorted((e for e in aa if age_at_move < age_months(e, "From")), key=lambda e: (age_months(e, "From"), rank(e)))
    if later:
        e = later[0]
        ready = add_months(born, age_months(e, "From"))
        return short_class(e), f"Under the AA class minimum age ({ym(age_months(e, 'From'))}) until {ready:%b %Y}"
    return "", f"{NO_AA} for this age"


def already_in_aa(ix: Index, reg: dict) -> str:
    pid = (reg.get("participant") or {}).get("id")
    if not pid:
        return ""
    for other in ix.regs_by_account.get((reg.get("account") or {}).get("id"), []):
        if other is reg or (other.get("participant") or {}).get("id") != pid:
            continue
        if other.get("status") in ("ACTIVE", "PAUSED", "CREATED") and is_aa(ix.event_of(other)):
            return f"Already registered for AA: {short_class(ix.event_of(other))}"
    return ""


def rows(ix: Index, year: int | None = None) -> list[list]:
    year = year or target_year(ix.today)
    summer_end, fall_end = date(year, 8, 31), date(year, 12, 31)
    out: list[tuple[tuple, list]] = []
    for r in ix.registrations:
        status = STATUSES.get(r.get("status"))
        ev = ix.event_of(r)
        if not status or not is_tots(ev):
            continue
        flags: list[str] = []
        top, flag = top_age(ev)
        if flag:
            flags.append(flag)
        born_s = (r.get("participant") or {}).get("birthdate")
        base = [child_first(r)]
        tail = [venue(ev), ev.get("effectiveName") or ev.get("label") or ""]
        if not born_s or top is None:
            if not born_s:
                flags.append("No birthdate in YAU")
            out.append(((GROUP_ORDER[GROUP_CHECK], date.max, venue(ev), child_first(r)),
                        [GROUP_CHECK, *base, "", "", *tail, "", *contact_cols(r), status, "; ".join(flags)]))
            continue
        born = date.fromisoformat(born_s[:10])
        reach = add_months(born, top)
        if reach > fall_end:
            continue
        group = GROUP_SUMMER if reach <= summer_end else GROUP_FALL
        age_now = months_between(born, ix.today)
        month = f"{reach:%b %Y}" + (" (already reached)" if reach <= ix.today else "")
        suggestion, flag = suggest_aa(ix, ev, max(age_now, top + 1), born)
        flags += [f for f in (flag, already_in_aa(ix, r)) if f]
        out.append(((GROUP_ORDER[group], reach, venue(ev), child_first(r)),
                    [group, *base, f"{age_now // 12}y+{age_now % 12}m", month, *tail, suggestion,
                     *contact_cols(r), status, "; ".join(flags)]))
    out.sort(key=lambda t: t[0])
    return [row for _, row in out]


def summary(table: list[list], year: int) -> tuple[str, str]:
    g = lambda name: sum(1 for r in table if r[0] == name)  # noqa: E731
    no_aa = sum(1 for r in table if NO_AA in r[-1])
    under = sum(1 for r in table if "Under the AA class minimum" in r[-1])
    headline = (f"Fall move-ups {year}: {len(table)} Tots children - {g(GROUP_SUMMER)} already due/summer, "
                f"{g(GROUP_FALL)} fall" + (f", {g(GROUP_CHECK)} need a birthdate" if g(GROUP_CHECK) else ""))
    venues = sorted({r[4] for r in table})
    key = (f"{no_aa} with no AA class at their venue; {under} too young for the venue's AA class at move-up; "
           f"venues: {', '.join(venues) or 'none'}")
    return headline, key
