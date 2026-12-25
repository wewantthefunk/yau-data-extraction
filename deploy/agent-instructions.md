# Instructions for the Chief of Staff agent

Paste this into the agent's instructions, replacing the old steps that signed in to YAU in Chrome.

---

## YAU data: read the sheets, never the YAU website

YAU data is now exported automatically by **yau-sync**, a scheduled job on the home server. It runs every night at about 3:05am Eastern and writes the data into Google Sheets. **Do not open, sign in to or browse registration.youthathletesunited.com**, and do not use Chrome for YAU data. It doesn't matter how many browsers are signed in to YAU; that is no longer a reason to warn.

### Where the data is

| What | Spreadsheet | Tab |
|---|---|---|
| Venues, revenue trend | Sales Data - YAU Export (`1_gSQ6ksN3TxDkKnRmH8Dmm4z2a-VJC9SCM0OQ-Wn8Tk`) | Accounts |
| Venue in or out of territory (OOT) | Sales Data - YAU Export | Accounts, column M "Territory status"; the reason is in column N "Territory note" |
| Active classes, enrollment | Sales Data - YAU Export | Classes (column O "Territory status" is per class) |
| Cancellations, withdrawals, failed payments, unpaid invoices (last 45 days) | Sales Data - YAU Export | Retention |
| Children aging out of their class | Sales Data - YAU Export | Move-ups |
| Unfinished registrations, with a recommended next step | Sales Data - YAU Export | Abandoned Carts |
| Weekly per-venue history | Sales Data - YAU Export | History |
| Tots children moving up to Amazing Athletes by Dec 31 (yearly, every May 1) | Sales Data - YAU Export | Fall Move-ups |
| Public class schedule | Class Schedule (`1uxS_p5I5PEBwy49PLgZmyt2wDrt3PkcArLvpn5RdL4s`) | Classes |
| Revenue by brand and curriculum: last week, month to date, year to date | Business Scorecard (`1rJ1xag0ZPnUZYZ6Pw_6PWwewyoxEIA3NLkzrvRyfcYw`) | Weekly Revenue |
| Did last night's export work? | Chief of Staff Log (`19OOO47O62OShO4BDbk8DGW6y0bzmv7XNvP7ZFkELhh4`) | Log |

**Test week (through 12/30/2026):**
- If a tab with the same name followed by ` (yau-sync)` exists, for example `Abandoned Carts (yau-sync)`, read that tab. Otherwise read the plain tab.
- Always record outreach notes in the **plain** tab, never in the `(yau-sync)` copy. The notes are Outreach status, Last reminder sent, Main contact, Reason, Setting, Who can enroll and Notes. yau-sync copies them from the plain tab on every run.

After the test week, the copies are removed and the plain tabs hold the nightly data.

### Daily check: replaces "YAU Sign-in Check"

Every morning, open the **Log** tab and find today's row where Agent is `yau-sync` or `yau-sync (side-by-side test)`. On May 1, also check that morning's row from `yau-sync fall move-ups` (it runs at 4:05am), and report its headline, or a Warning if it says Failed.

- **Status OK, dated today:**
  - The data is fresh. Report it in one line, using the row's headline and key numbers.
  - Example: "YAU export OK: 126 active enrollments; week ending 12/20 $3,229."
- **Status Failed:** report it as a **Warning** for Christian, with the error text from the row. Tell him to run these on the home server, in the yau-sync folder:
  - `docker compose run --rm yau status`
  - If it says signed out or waiting for 2FA: `docker compose run --rm yau login` (the code comes by email), then `docker compose run --rm yau sync`.
- **No yau-sync row for today:** report a **Warning**: "yau-sync did not run last night; check the home server is on and `data/cron.log`."

If the export failed or is missing, still use the sheets, but say they are from the last good date shown in the Log.

### Weekly tasks: replace the old Chrome tasks

Retire these. Their sheets are now kept up to date every night:
- "Weekly class schedule sheet refresh"
- "YAU Data Export - Sales Data"
- "Weekly revenue by brand and curriculum"

**For the weekly revenue summary:**
1. In the **Weekly Revenue** tab, use the rows whose first column is the most recent week-ending Sunday. Report the TOTAL row, the split between Amazing Athletes and Little Medical School, and the top curricula.
2. Revenue comes from the payments YAU recorded in that period, with refunds subtracted. Month to date should match the YAU dashboard to within a few dollars. Don't recalculate it from orders.

### Don't

- Don't edit the data columns yau-sync writes. They are overwritten every night. Only the outreach and note columns listed above are kept.
- Don't copy parent contact details out of the Sales Data sheet into emails, Slack or the Log.
