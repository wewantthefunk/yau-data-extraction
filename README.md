# yau-sync

Read-only export of YAU admin data for BCRW Enterprises (Amazing Athletes and Little Medical School, North Baltimore/Harford). It replaces the Chrome-based Claude tasks with a plain Python program that runs on a schedule. No browser and no AI are involved.

**Status:** sign-in, export and Sheets writing all work against the live systems. `yau sync` currently writes **side-by-side copy tabs** named "<tab> (yau-sync)" so they can be compared with the Chrome tasks' output; the real tabs are untouched until it runs with `--live`.

## Quick start (Docker)

```bash
printf 'YAU_EMAIL=you@example.com\nYAU_PASSWORD=...\n' > .env && chmod 600 .env
mkdir -p data && chmod 700 data

docker build --target test -t yau-sync:test . && docker run --rm yau-sync:test   # offline tests
docker compose build
docker compose run --rm yau login          # sends email/password; stops if YAU sends a 2FA code
docker compose run --rm yau verify 123456  # finish with that code (only if asked)
docker compose run --rm yau status         # expiry times only; never prints tokens
docker compose run --rm yau test           # one read-only API call (registration statuses)
docker compose run --rm yau refresh        # forces a refresh and reports whether the refresh token rotated
docker compose run --rm yau export         # saves classes, registrations and orders to data/raw/<date>/
docker compose run --rm yau sheets-check   # read-only: can the service account open every Google Sheet?
docker compose run --rm yau sync --dry-run # build every tab and print row counts; writes nothing
docker compose run --rm yau sync           # export + write '(yau-sync)' copy tabs + a line in the Chief of Staff Log
docker compose run --rm yau sync --live    # write the real tabs (after the side-by-side week)
```

## Schedule

Moving to another computer: see `deploy/NEW-SERVER.md`.

`deploy/yau-sync.cron` runs the sync nightly at 3:05am ET, refreshes the YAU session every 6 hours, and writes the Fall Move-ups list every May 1 at 4:05am. Install it with `crontab -l | cat - deploy/yau-sync.cron | crontab -`.

## Rules

All report rules live in `yau_sync/rules.py` (fixed rules, no AI). Owner columns are kept across runs: Accounts (Type, Main contact), Retention (Reason, Outreach status), Abandoned Carts (Outreach status, Last reminder sent, Reminder history), Class Schedule (Setting, Who can enroll, Notes). History and Weekly Revenue replace only the current week's rows.

**Territory status** (Accounts column M, Classes column O) follows the YAU admin's own steps, per location and brand:
1. A mark set by hand on the location for that brand wins, in or out.
2. Otherwise it is in if the zip code is on the brand's territory list.
3. Otherwise it is "Out of territory (OOT)" if the franchise has a default territory for such locations.
4. Otherwise "Unknown".

A venue is OOT if any of its active classes is (past classes are used if none are active). Accounts column N, "Territory note", gives the reason and says when classes disagree. Agents read Accounts A:L by position, so only add columns after them.

Credentials come from `.env` (passed in by Compose). The Google service account key goes in `data/google-service-account.json` (chmod 600); the project needs the Sheets API and the Drive API enabled. Tokens live in `./data/tokens.json` (mounted at `/data`, permissions 600). The container runs as uid 1000. Never commit `.env` or `data/`.

## Safety rules
- **Read-only.** `YauClient.query()` refuses any GraphQL `mutation`. Only `yau_sync/auth.py` sends the three sign-in mutations.
- Never request or store payment-card fields (`paymentMethod`, `lastFour`, `expiry`, `nameOnCard`) or medical or allergy fields.
- Never print or log tokens or passwords.

See **HANDOFF.md** for what has been learned about the API and what to build next.

## Fall move-ups (yearly)

`docker compose run --rm yau fall-moveups` writes the **Fall Move-ups** tab in Sales Data - YAU Export, and adds an OK or Failed line to the Chief of Staff Log. Cron runs it every May 1; run it by hand any time. Options: `--year 2027`, `--dry-run` (first names only, writes nothing), `--no-log`, `--snapshot DIR`.

It lists every Active or Paused child in an Amazing Tots class who reaches the class's top age by December 31:
- **Top age:** taken from the class name or code, e.g. "(1y.6m-2y.8m)". If the name has no range, YAU's age settings are used and the row is flagged.
- **Year:** the coming fall, so this year until Aug 31, then next year.
- **Groups:** "Already due / summer" if the child reaches the top age by Aug 31, "Fall" if Sep 1 to Dec 31, and "Check - no birthdate" if YAU has no birthdate.
- **Suggested AA class:** an active class at the same venue whose program starts with "Amazing Athletes" (Hip Hop Dance and Karate Zoo don't count). The core Amazing Athletes program comes first, then a class on the same weekday.
- **Flags:**
  - "No AA class at this venue".
  - "Under the AA class minimum age (…) until <month>": the venue's AA class starts older than the Tots class ends.
  - "Already registered for AA".
