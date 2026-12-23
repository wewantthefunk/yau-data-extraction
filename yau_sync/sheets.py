"""Google Sheets access through a service account (no browser)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import gspread
from google.oauth2.service_account import Credentials

DEFAULT_KEY_FILE = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "/data/google-service-account.json")
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    # Lets us ask Drive whether we can edit a file, without touching it.
    "https://www.googleapis.com/auth/drive.metadata.readonly",
]

# Spreadsheet id -> (friendly name, tabs this program writes)
SPREADSHEETS = {
    "1_gSQ6ksN3TxDkKnRmH8Dmm4z2a-VJC9SCM0OQ-Wn8Tk": (
        "Sales Data - YAU Export",
        ["Accounts", "Classes", "Retention", "Move-ups", "Abandoned Carts", "History", "Read me"]),
    "1uxS_p5I5PEBwy49PLgZmyt2wDrt3PkcArLvpn5RdL4s": ("Class Schedule", ["Classes"]),
    "1rJ1xag0ZPnUZYZ6Pw_6PWwewyoxEIA3NLkzrvRyfcYw": ("Business Scorecard", ["Weekly Revenue"]),
    "19OOO47O62OShO4BDbk8DGW6y0bzmv7XNvP7ZFkELhh4": ("Chief of Staff Log", ["Log"]),
}


def connect(key_file: str = DEFAULT_KEY_FILE) -> gspread.Client:
    return gspread.authorize(Credentials.from_service_account_file(key_file, scopes=SCOPES))


@dataclass
class SheetCheck:
    spreadsheet_id: str
    name: str
    title: str | None = None
    can_edit: bool | None = None
    edit_note: str | None = None  # why can_edit is unknown
    missing_tabs: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.can_edit is not False and not self.missing_tabs


def can_edit(gc: gspread.Client, spreadsheet_id: str) -> tuple[bool | None, str | None]:
    """(True/False, None) from Drive's capabilities, or (None, reason) if Drive can't be asked."""
    try:
        resp = gc.http_client.request(
            "get", f"https://www.googleapis.com/drive/v3/files/{spreadsheet_id}",
            params={"fields": "capabilities/canEdit", "supportsAllDrives": "true"})
        return bool(resp.json().get("capabilities", {}).get("canEdit")), None
    except gspread.exceptions.APIError as exc:
        msg = str(exc)
        if "Drive API has not been used" in msg or "disabled" in msg:
            return None, "Drive API is off in the service account's Google Cloud project"
        return None, msg[:200]
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)[:200]


def check_access(gc: gspread.Client) -> list[SheetCheck]:
    """Read-only check: open each spreadsheet, confirm its tabs, ask Drive if we can edit."""
    out = []
    for sid, (name, tabs) in SPREADSHEETS.items():
        chk = SheetCheck(sid, name)
        try:
            sh = gc.open_by_key(sid)
            chk.title = sh.title
            have = {ws.title for ws in sh.worksheets()}
            chk.missing_tabs = [t for t in tabs if t not in have]
            chk.can_edit, chk.edit_note = can_edit(gc, sid)
        except gspread.exceptions.APIError as exc:
            chk.error = f"{exc.response.status_code}: {exc.response.json().get('error', {}).get('message', exc)}"
        except Exception as exc:  # noqa: BLE001
            chk.error = str(exc)
        out.append(chk)
    return out
