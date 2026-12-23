"""Command line: yau login | resend | verify | refresh | status | test | export"""

from __future__ import annotations

import argparse
import getpass
import os
import socket
import sys
from pathlib import Path

from .auth import TWO_FACTOR_CHANNELS, TokenStore, TwoFactorRequired, YauAuth, YauAuthError
from .client import YauApiError, YauClient, smoke_test
from .export import save_snapshot, take_snapshot


def load_env_file(path: Path) -> None:
    """Read KEY=VALUE lines into os.environ (existing variables win). No output."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def _device_name() -> str:
    return f"yau-sync@{socket.gethostname()}"


def cmd_login(auth: YauAuth, args) -> int:
    email = args.email or os.environ.get("YAU_EMAIL") or input("YAU email: ").strip()
    password = os.environ.get("YAU_PASSWORD") or getpass.getpass("YAU password: ")
    try:
        auth.login(email, password)
    except TwoFactorRequired as tf:
        channel = args.channel
        token = auth.send_two_factor_code(tf.two_factor_token, channel)
        where = (tf.email_masked if channel == "email" else tf.phone_masked) or f"your {channel}"
        if sys.stdin.isatty():
            code = input(f"YAU sent a code to {where}. Enter it: ").strip()
            auth.verify_two_factor(token, code, device_name=_device_name())
        else:
            print(f"YAU sent a code to {where}. Finish with: yau verify <code>")
            return 0
    print("Signed in.")
    return cmd_status(auth, args)


def cmd_resend(auth: YauAuth, args) -> int:
    pending = auth.tokens.pending_two_factor
    if not pending:
        print("ERROR: no sign-in is waiting for a code. Run `yau login` first.", file=sys.stderr)
        return 2
    auth.send_two_factor_code(pending, args.channel)
    print(f"YAU sent a new code by {args.channel}. Finish with: yau verify <code>")
    return 0


def cmd_verify(auth: YauAuth, args) -> int:
    pending = auth.tokens.pending_two_factor
    if not pending:
        print("ERROR: no sign-in is waiting for a code. Run `yau login` first.", file=sys.stderr)
        return 2
    auth.verify_two_factor(pending, args.code.strip(), device_name=_device_name())
    print("Signed in.")
    return cmd_status(auth, args)


def cmd_refresh(auth: YauAuth, args) -> int:
    before = auth.tokens.refresh_token
    auth.refresh()
    rotated = auth.tokens.refresh_token != before
    print(f"Refreshed. Refresh token rotated: {'yes' if rotated else 'no'}")
    return cmd_status(auth, args)


def cmd_status(auth: YauAuth, args) -> int:
    for k, v in auth.status().items():
        print(f"  {k:16} {v}")
    return 0


def cmd_test(auth: YauAuth, args) -> int:
    statuses = smoke_test(YauClient(auth))
    print(f"API OK. Registration statuses: {', '.join(statuses)}")
    return 0


def cmd_export(auth: YauAuth, args) -> int:
    from datetime import date
    since = date.fromisoformat(args.orders_since) if args.orders_since else None
    snap = take_snapshot(YauClient(auth), orders_since=since)
    where = save_snapshot(snap, Path(args.out))
    counts = ", ".join(f"{k} {v}" for k, v in snap.counts().items())
    print(f"Exported {counts} to {where}")
    return 0


def cmd_sheets_check(auth: YauAuth, args) -> int:
    from .sheets import check_access, connect
    gc = connect()
    print(f"Service account: {gc.http_client.auth.service_account_email}")
    results = check_access(gc)
    for r in results:
        if r.error:
            print(f"  FAIL  {r.name}: {r.error}")
            continue
        edit = {True: "can edit", False: "READ-ONLY (share as Editor)",
                None: f"edit access unknown ({r.edit_note})"}[r.can_edit]
        tabs = f"missing tabs: {', '.join(r.missing_tabs)}" if r.missing_tabs else "all tabs present"
        print(f"  {'OK  ' if r.ok else 'FAIL'}  {r.name} ('{r.title}'): {edit}; {tabs}")
    return 0 if all(r.ok for r in results) else 1


def cmd_sync(auth: YauAuth, args) -> int:
    from . import rules, sync
    if args.snapshot:
        snap = sync.load_snapshot(Path(args.snapshot))
    else:
        snap = take_snapshot(YauClient(auth))
        print(f"Exported to {save_snapshot(snap, Path(args.out))}")
    if args.dry_run:
        built = sync.build(snap)
        for s in built.specs:
            print(f"  {s.tab:16} {len(s.rows):4} rows  ({s.spreadsheet_id[:6]}…)")
        headline, key = sync.summary(built)
        print(f"  {headline}\n  {key}")
        return 0
    from .sheets import connect
    gc = connect()
    side = not args.live
    try:
        built = sync.run(gc, snap, side_by_side=side, log=not args.no_log)
    except Exception as exc:  # noqa: BLE001
        if not args.no_log:
            try:
                sync.log_failure(gc, f"{type(exc).__name__}: {exc}", side, rules.today_et())
            except Exception:  # noqa: BLE001
                pass
        raise
    where = "copy tabs '(yau-sync)'" if side else "LIVE tabs"
    print(f"Wrote {where}:")
    for s in built.specs:
        print(f"  {s.tab:16} {s.written:4} rows")
    print("Logged OK line to Chief of Staff Log." if not args.no_log else "Chief of Staff Log skipped (--no-log).")
    return 0


def cmd_fall_moveups(auth: YauAuth, args) -> int:
    from . import fall_moveups, rules, sync
    if args.snapshot:
        snap = sync.load_snapshot(Path(args.snapshot))
    else:
        snap = take_snapshot(YauClient(auth))
        print(f"Exported to {save_snapshot(snap, Path(args.out))}")
    if args.dry_run:
        spec, _, year = sync.build_fall_moveups(snap, args.year)
        headline, key = fall_moveups.summary(spec.rows, year)
        print(f"  {headline}\n  {key}")
        for r in spec.rows:  # first names only; no parent contacts on screen
            print(f"  {r[0]:22} {r[1]:12} {r[3]:28} {r[4]}  {('[' + r[-1] + ']') if r[-1] else ''}")
        return 0
    from .sheets import connect
    gc = connect()
    try:
        spec, year = sync.run_fall_moveups(gc, snap, args.year, log=not args.no_log)
    except Exception as exc:  # noqa: BLE001
        if not args.no_log:
            try:
                sync.log_failure(gc, f"{type(exc).__name__}: {exc}", False, rules.today_et(), agent=sync.FALL_AGENT)
            except Exception:  # noqa: BLE001
                pass
        raise
    print(f"Wrote '{fall_moveups.TAB}' ({year}): {spec.written} rows")
    print("Logged OK line to Chief of Staff Log." if not args.no_log else "Chief of Staff Log skipped (--no-log).")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="yau", description="YAU admin API helper (read-only)")
    p.add_argument("--token-file", help="where tokens are kept (default ~/.config/yau-sync/tokens.json)")
    p.add_argument("--env-file", default=os.environ.get("YAU_ENV_FILE", ".env"),
                   help="KEY=VALUE file with YAU_EMAIL / YAU_PASSWORD (default ./.env)")
    sub = p.add_subparsers(dest="cmd", required=True)
    lp = sub.add_parser("login", help="sign in (asks for password, and a 2FA code if YAU sends one)")
    lp.add_argument("--email")
    default_channel = os.environ.get("YAU_2FA_CHANNEL", "email")
    lp.add_argument("--channel", choices=TWO_FACTOR_CHANNELS, default=default_channel,
                    help="where YAU sends the 2FA code (default email; env YAU_2FA_CHANNEL)")
    rp = sub.add_parser("resend", help="send the 2FA code again, by email or sms")
    rp.add_argument("channel", nargs="?", choices=TWO_FACTOR_CHANNELS, default="email")
    vp = sub.add_parser("verify", help="finish a sign-in with the 2FA code YAU sent")
    vp.add_argument("code")
    sub.add_parser("refresh", help="get a new access token now")
    sub.add_parser("status", help="show expiry times (never the tokens)")
    sub.add_parser("test", help="make one read-only API call")
    sy = sub.add_parser("sync", help="export from YAU and write the Google Sheets (copy tabs unless --live)")
    sy.add_argument("--live", action="store_true", help="write the real tabs instead of '(yau-sync)' copies")
    sy.add_argument("--dry-run", action="store_true", help="build the rows and print counts; write nothing")
    sy.add_argument("--no-log", action="store_true", help="don't add a line to the Chief of Staff Log")
    sy.add_argument("--snapshot", help="use a saved snapshot folder (e.g. /data/raw/2026-12-22) instead of exporting")
    sy.add_argument("--out", default=os.environ.get("YAU_EXPORT_DIR", "/data/raw"))
    fm = sub.add_parser("fall-moveups", help="list Tots children reaching their top age by Dec 31 (Fall Move-ups tab)")
    fm.add_argument("--year", type=int, help="the fall to plan for (default: this year until Aug 31, then next year)")
    fm.add_argument("--dry-run", action="store_true", help="build the rows and print them; write nothing")
    fm.add_argument("--no-log", action="store_true", help="don't add a line to the Chief of Staff Log")
    fm.add_argument("--snapshot", help="use a saved snapshot folder instead of exporting")
    fm.add_argument("--out", default=os.environ.get("YAU_EXPORT_DIR", "/data/raw"))
    sub.add_parser("sheets-check", help="read-only check that the service account can open every Google Sheet")
    ep = sub.add_parser("export", help="save classes, registrations and orders as a dated JSON snapshot")
    ep.add_argument("--out", default=os.environ.get("YAU_EXPORT_DIR", "/data/raw"))
    ep.add_argument("--orders-since", help="only orders dated on or after YYYY-MM-DD (default: all)")
    args = p.parse_args(argv)
    load_env_file(Path(args.env_file))

    store = TokenStore(args.token_file) if args.token_file else TokenStore()
    auth = YauAuth(store=store)
    try:
        return {"login": cmd_login, "resend": cmd_resend, "verify": cmd_verify, "refresh": cmd_refresh, "status": cmd_status, "test": cmd_test, "export": cmd_export, "sheets-check": cmd_sheets_check, "sync": cmd_sync, "fall-moveups": cmd_fall_moveups}[args.cmd](auth, args)
    except (YauAuthError, YauApiError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
