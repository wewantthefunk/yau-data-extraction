"""One run: export from YAU, build every tab, write to Google Sheets, log the result."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import rules
from .export import Snapshot

SALES = "1_gSQ6ksN3TxDkKnRmH8Dmm4z2a-VJC9SCM0OQ-Wn8Tk"
SCHEDULE = "1uxS_p5I5PEBwy49PLgZmyt2wDrt3PkcArLvpn5RdL4s"
SCORECARD = "1rJ1xag0ZPnUZYZ6Pw_6PWwewyoxEIA3NLkzrvRyfcYw"
LOG = "19OOO47O62OShO4BDbk8DGW6y0bzmv7XNvP7ZFkELhh4"
SALES_URL = f"https://docs.google.com/spreadsheets/d/{SALES}"


def load_snapshot(day_dir: Path) -> Snapshot:
    parts = {n: json.loads((day_dir / f"{n}.json").read_text()) for n in ("events", "registrations", "orders")}
    terr_file = day_dir / "territory.json"  # snapshots before 2026-12-24 don't have it
    territory = json.loads(terr_file.read_text())["results"] if terr_file.is_file() else {}
    return Snapshot(parts["events"]["taken_at"], parts["events"]["results"],
                    parts["registrations"]["results"], parts["orders"]["results"], territory)


@dataclass
class Built:
    specs: list
    ix: rules.Index
    payments: list


def build(snap: Snapshot, today=None) -> Built:
    from .writer import TabSpec
    ix = rules.Index.build(snap.events, snap.registrations, snap.orders, today=today, territory=snap.territory)
    pays = rules.payments(ix)
    today = ix.today
    specs = [
        TabSpec(SALES, "Classes", rules.CLASSES_HEADERS, rules.classes_rows(ix)),
        TabSpec(SALES, "Accounts", rules.ACCOUNTS_HEADERS, rules.accounts_rows(ix, pays),
                key=["Venue"], keep=["Type", "Main contact"]),
        TabSpec(SALES, "Retention", rules.RETENTION_HEADERS, rules.retention_rows(ix),
                key=["Registration ID", rules.RETENTION_HEADERS[1]], keep=["Reason (if known)", "Outreach status"]),
        TabSpec(SALES, "Move-ups", rules.MOVE_UPS_HEADERS, rules.move_ups_rows(ix)),
        TabSpec(SALES, "Abandoned Carts", rules.CARTS_HEADERS, rules.carts_rows(ix),
                key=["Registration ID"],
                keep=["Outreach status", "Last reminder sent", rules.CARTS_HEADERS[-1]],
                after_merge=lambda rows: rules.recompute_cart_recommendations(rows, today)),
        TabSpec(SALES, "History", rules.HISTORY_HEADERS, rules.history_rows(ix, pays), mode="week"),
        TabSpec(SCHEDULE, "Classes", rules.SCHEDULE_HEADERS, rules.schedule_rows(ix),
                key=["Class ID"], keep=["Setting", "Who can enroll", "Notes"],
                fallback_key=["Center"], fallback_keep=["Setting", "Who can enroll"]),
        TabSpec(SCORECARD, "Weekly Revenue", rules.WEEKLY_REVENUE_HEADERS, rules.weekly_revenue_rows(ix, pays),
                mode="week"),
    ]
    return Built(specs, ix, pays)


def summary(b: Built) -> tuple[str, str]:
    n = {s.tab if s.spreadsheet_id != SCHEDULE else "Schedule": len(s.rows) for s in b.specs}
    headline = (f"{n['Accounts']} venues, {n['Classes']} classes, {n['Retention']} retention cases, "
                f"{n['Move-ups']} move-ups, {n['Abandoned Carts']} abandoned carts")
    acc = next(s for s in b.specs if s.tab == "Accounts")
    enrolled = sum(r[4] for r in acc.rows)
    rev90 = sum(r[7] for r in acc.rows)
    prior = sum(r[8] for r in acc.rows)
    status = rules.ACCOUNTS_HEADERS.index("Territory status")
    oot = [r[0] for r in acc.rows if r[status] == rules.OUT_OF_TERRITORY]
    hist = next(s for s in b.specs if s.tab == "History")
    week_rev = sum(r[5] for r in hist.rows)
    cancels = sum(r[7] for r in hist.rows)
    week = hist.rows[0][0] if hist.rows else ""
    key = (f"{enrolled} active enrollments; revenue last 90 days ${rev90:,.2f} (prior 90 days ${prior:,.2f}); "
           f"week ending {week} ${week_rev:,.2f}; {cancels} cancellations that week; "
           f"OOT venues: {len(oot)}" + (f" ({', '.join(oot)})" if oot else ""))
    return headline, key


def run(gc, snap: Snapshot, side_by_side: bool = True, log: bool = True, today=None) -> Built:
    from .writer import append_row, set_cell_next_to, write
    b = build(snap, today=today)
    for spec in b.specs:
        write(gc, spec, side_by_side=side_by_side)
    if not side_by_side:
        set_cell_next_to(gc, SALES, "Read me", "Last export", f"{b.ix.today.isoformat()} — OK (yau-sync)")
    if log:
        headline, key = summary(b)
        agent = "yau-sync" + (" (side-by-side test)" if side_by_side else "")
        note = "Wrote '(yau-sync)' copy tabs for comparison; real tabs untouched." if side_by_side else ""
        append_row(gc, LOG, "Log", [b.ix.today.isoformat(), agent, "OK", headline, key, note,
                                    "$150K gross", SALES_URL])
    return b


def log_failure(gc, error: str, side_by_side: bool, today, agent: str | None = None) -> None:
    from .writer import append_row
    agent = agent or "yau-sync" + (" (side-by-side test)" if side_by_side else "")
    append_row(gc, LOG, "Log", [today.isoformat(), agent, "Failed", error[:300], "",
                                "Check the yau-sync container logs; run `yau status` and `yau test`.",
                                "$150K gross", SALES_URL])


FALL_AGENT = "yau-sync fall move-ups"


def build_fall_moveups(snap: Snapshot, year: int | None = None, today=None):
    from . import fall_moveups
    from .writer import TabSpec
    ix = rules.Index.build(snap.events, snap.registrations, snap.orders, today=today)
    year = year or fall_moveups.target_year(ix.today)
    spec = TabSpec(SALES, fall_moveups.TAB, fall_moveups.HEADERS, fall_moveups.rows(ix, year), direct=True)
    return spec, ix, year


def run_fall_moveups(gc, snap: Snapshot, year: int | None = None, log: bool = True, today=None):
    from . import fall_moveups
    from .writer import append_row, write
    spec, ix, year = build_fall_moveups(snap, year, today)
    write(gc, spec)
    if log:
        headline, key = fall_moveups.summary(spec.rows, year)
        append_row(gc, LOG, "Log", [ix.today.isoformat(), FALL_AGENT, "OK", headline, key,
                                    f"Wrote '{fall_moveups.TAB}' tab in Sales Data - YAU Export.",
                                    "$150K gross", SALES_URL])
    return spec, year
