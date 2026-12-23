"""Write rows into Google Sheets tabs, keeping the columns owners edit.

Two modes per tab:
* replace: the tab is rebuilt each run. Owner columns (``keep``) are copied
  from the live tab by key, so edits survive.
* week: rows whose first column equals this week's date are replaced; older
  weeks are left alone (History, Weekly Revenue).

Side-by-side (the default until the owners switch over): rows go to a copy
tab named "<tab> (yau-sync)", created if needed. Owner columns are still read
from the real tab, so the copy can be compared with it line by line. The real
tabs are not touched. A tab with ``direct`` set (e.g. Fall Move-ups, which
only yau-sync writes) is always written itself, and created if it is missing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Sequence

import gspread

COPY_SUFFIX = " (yau-sync)"


@dataclass
class TabSpec:
    spreadsheet_id: str
    tab: str
    headers: list[str]
    rows: list[list]
    mode: str = "replace"                       # "replace" or "week"
    key: Sequence[str] = ()                     # header names that identify a row
    keep: Sequence[str] = ()                    # owner columns copied from the live tab
    fallback_key: Sequence[str] = ()            # second key for keep (e.g. Venue when Class ID is new)
    fallback_keep: Sequence[str] = ()
    after_merge: Callable[[list[list]], None] | None = None
    direct: bool = False                        # always write this tab itself, creating it if missing
    written: int = field(default=0, init=False)


def _key(row: list, idx: Sequence[int]) -> tuple:
    return tuple(str(row[i]).strip() if i < len(row) else "" for i in idx)


def merge_kept(spec: TabSpec, live: list[list]) -> list[list]:
    """Copy owner columns from the live tab into spec.rows (by key, then fallback key)."""
    if not live or not spec.keep:
        return spec.rows
    live_head = live[0]
    col = {h: i for i, h in enumerate(spec.headers)}
    live_col = {h: i for i, h in enumerate(live_head)}
    if not all(k in live_col for k in spec.key):
        return spec.rows

    def table(keys: Sequence[str], keep: Sequence[str]) -> dict[tuple, dict[str, str]]:
        idx = [live_col[k] for k in keys]
        out: dict[tuple, dict[str, str]] = {}
        for row in live[1:]:
            vals = {h: row[live_col[h]] for h in keep if h in live_col and live_col[h] < len(row) and str(row[live_col[h]]).strip()}
            if vals:
                out.setdefault(_key(row, idx), vals)
        return out

    primary = table(spec.key, spec.keep)
    fallback = table(spec.fallback_key, spec.fallback_keep) if spec.fallback_key and all(
        k in live_col for k in spec.fallback_key) else {}
    key_idx = [col[k] for k in spec.key]
    fb_idx = [col[k] for k in spec.fallback_key]
    for row in spec.rows:
        found = primary.get(_key(row, key_idx))
        if found is None and fallback:
            found = fallback.get(_key(row, fb_idx))
        for h, v in (found or {}).items():
            row[col[h]] = v
    return spec.rows


def week_merge(spec: TabSpec, existing: list[list]) -> list[list]:
    """Existing rows minus this week's (first column), then this week's new rows."""
    weeks = {str(r[0]) for r in spec.rows}
    old = [r for r in existing[1:] if r and str(r[0]) not in weeks]
    return old + spec.rows


def _worksheet(sh: gspread.Spreadsheet, title: str, headers: list[str], create: bool) -> gspread.Worksheet:
    try:
        return sh.worksheet(title)
    except gspread.WorksheetNotFound:
        if not create:
            raise
        ws = sh.add_worksheet(title=title, rows=200, cols=max(len(headers), 10))
        ws.update([headers], "A1", value_input_option="RAW")
        ws.freeze(rows=1)
        return ws


def write(gc: gspread.Client, spec: TabSpec, side_by_side: bool = True) -> int:
    sh = gc.open_by_key(spec.spreadsheet_id)
    if spec.direct:
        live_ws = _worksheet(sh, spec.tab, spec.headers, create=True)
        side_by_side = False
    else:
        live_ws = sh.worksheet(spec.tab)
    live = live_ws.get_all_values()
    target = _worksheet(sh, spec.tab + COPY_SUFFIX, spec.headers, create=True) if side_by_side else live_ws

    merge_kept(spec, live)
    if spec.after_merge:
        spec.after_merge(spec.rows)

    if spec.mode == "week":
        existing = target.get_all_values() if side_by_side else live
        body = week_merge(spec, existing)
    else:
        body = spec.rows

    values = [spec.headers] + body
    need_rows, need_cols = len(values) + 10, max(len(spec.headers), 1)
    if target.row_count < need_rows or target.col_count < need_cols:
        target.resize(rows=max(target.row_count, need_rows), cols=max(target.col_count, need_cols))
    target.batch_clear([f"A2:{gspread.utils.rowcol_to_a1(target.row_count, max(target.col_count, need_cols))}"])
    target.update(values, "A1", value_input_option="RAW")
    spec.written = len(body)
    return spec.written


def append_row(gc: gspread.Client, spreadsheet_id: str, tab: str, row: list) -> None:
    gc.open_by_key(spreadsheet_id).worksheet(tab).append_row(row, value_input_option="RAW",
                                                             table_range="A1")


def set_cell_next_to(gc: gspread.Client, spreadsheet_id: str, tab: str, label: str, value: str) -> bool:
    """Put value in the cell right of the first cell equal to label (e.g. 'Last export' in Read me)."""
    ws = gc.open_by_key(spreadsheet_id).worksheet(tab)
    cell = ws.find(label, in_column=1)
    if not cell:
        return False
    ws.update_cell(cell.row, cell.col + 1, value)
    return True
