# Handoff for Claude Code

You are continuing a project for Christian Strama (BCRW Enterprises). Work on the Linux machine that will run this program. Unlike the cloud session that wrote step 1, you can reach `https://registration.youthathletesunited.com`.

## Goal
On a schedule, export YAU admin data into the owners' existing Google Sheets, with the same tabs and columns the Claude agents read today. Then the four Chrome-based scheduled tasks can be retired: "Weekly class schedule sheet refresh", "YAU Data Export - Sales Data", "Weekly revenue by brand and curriculum" and "YAU Sign-in Check". It must be deterministic: plain Python, no AI, no browser.

## What was learned in discovery (2026-12-22, from the live admin app)
- Endpoints: `POST /api/graphql?f=<operationName>` (queries and mutations) and `POST /api/read/graphql?q=<operationName>` (read replica).
- Headers: `content-type: application/json`, `x-client-site: admin`, `authorization: Bearer <accessToken>`, `x-device-token: <deviceToken>`.
- A direct request built this way from the page succeeded (`registrationFilters`), so this is the right approach.
- Tokens: access token is an HS512 JWT valid for 60 minutes. Refresh token is a JWT valid for 48 hours. The device token is a 64-character opaque string.
- Sign-in mutations (exact text in `yau_sync/auth.py`): `authentication(email, password, scope:"ADMIN")`, `verifyTwoFactor(code, deviceName, trustDevice)`, `refreshToken(token)`.
- YAU also has official **access tokens** (Admin → Access Tokens, created only by YAU corporate) and an **MCP server** at `/api/mcp`. Both are "coming soon" for franchisees (YAU tech, 12/22). When an access token arrives, add it as an auth option. It should replace sign-in and refresh entirely.

## Step 1: verify sign-in live (do this first, with Christian present for any 2FA code)
1. `yau login`. Confirm whether 2FA is required.
2. If 2FA is required: confirm that `verifyTwoFactor` accepts the `twoFactorToken` as `authorization: Bearer ...` (our assumption). If it doesn't, inspect the error and adjust. `trustDevice: true` should return a `deviceToken` so later sign-ins skip 2FA.
3. `yau test` should print the registration statuses.
4. `yau refresh`. **Key question:** does the refresh token rotate (a new 48-hour token each time)? If yes, an hourly refresh keeps the session alive indefinitely. If no, plan for a sign-in every 48 hours: keep the password in an `.env` file readable only by the service user, and use the trusted device token so 2FA isn't needed again.
5. Check whether signing in here signs out Christian's browser session. Note the result.
6. Adjust the tests to match whatever you learn.

### Step 1 results (2026-12-22, verified live from Docker)
- 2FA is required. SMS codes did not arrive, so `yau login` now asks for the code by email (`sendTwoFactorCode(channel:"email")`, bearer = twoFactorToken; the reply may carry a new twoFactorToken). Then `yau verify <code>`.
- `trustDevice: true` returns a device token (trusted_device: yes).
- **The refresh token rotates**: each refresh returns a new 48-hour token. A refresh at least every 48h keeps the session alive with no password or 2FA. Schedule a refresh every 6h as a safety margin.
- Still open: does signing in here sign out the browser session? Does a fresh login with the trusted device token skip 2FA?

## Step 2: exporters (queries found on the live pages)
The admin queries ask for far more fields than we need. Write minimal queries yourself and request only the fields below.
- **Classes:** `eventsQuery($input: EventSearchInput, $paging: PagingInput)` → `franchiseEvents { paging { page pageSize total } results { id code label status published capacity activeEnrollments effectiveActiveEnrollments grossRevenue refunds ageFrom ageTo ageRangeLabel weekdays startDate endDate startTime endTime timeLabel monthlyFee upfrontFee registrationFee program { id name } ... } }`. The page sends input `{"statuses":["Active"],"classType":["class"]}` and paging `{page:0,pageSize:50}` (0-based). Venue/location fields: check the schema (the page loads `locationsQuery` too).
- **Registrations:** `registrationSearch($input: RegistrationSearchInput, $paging: PagingInput)` → `results { id status event { id code effectiveName label } account { id email firstName lastName fullName phone } ... }`. Paging also takes `sortBy:["id"], sortAsc:[false]`. Status values (from `registrationFilters`): Active, Inactive, "In Cart/Not Completed", "Payment Error", Processing, "Canceled/Withdrawn", Canceled, Withdrawn, Transferred, Paused, "Future Pause", "Future Withdrawal", Waitlisted, "Waitlist Expired/Archived", Completed. Find the input field for filtering by status in the schema; the page passes an empty input.
- **Orders:** `orderSearchQuery` → `orderSearch(input: OrderSearchInput, paging: PagingInput) { page pageSize pageTotal total results { id created billDate status orderType price paid balance account { id fullName email phone } lineItems { id registrationId type category description amount quantity netAmount lineItemEvent { id code label program { id name } } } } }`. Status values: Active, Pending, Paid, Canceled, Upcoming. Types: Online, Invoiced, "Recurring Billing", Auto-generated. **Do not request `paymentMethod` or `payments.data`.**
- **Notifications history** (for abandoned-cart reminders): not explored yet. Open the admin's notifications page with DevTools and find the query.
- **Dashboard** Revenue YTD and Refunds YTD: not explored yet.
- Use GraphQL introspection only if YAU allows it. Otherwise copy field names from the queries above.

### Step 2 progress (2026-12-22)
- `yau export` works live: classes (`franchiseEvents`, input `classType:["class"]`), registrations (`registrationSearch`, filter key `status: [..]`), orders (`orderSearch`, date filter `dateFrom`/`dateTo`). Child = `participant { firstName birthdate }`. ~7 s for everything.
- Still unexplored: Notifications History (reminder history), Dashboard Revenue YTD (`dashboardQuery` → `revenueCumulativeByMonthYear.primaryMonth.grossRevenueYTD` looks right).

### Territory status (2026-12-24)
- Introspection is off. The fields came from the admin page's own queries: `location.locationTerritoryOverrides { franchisorId territoryId outOfTerritory }` (the owners' marks, one per brand; also available inside `franchiseEvents`), `franchiseTerritories(franchiseId)` (zip lists) and `franchise.settings.defaultOutOfTerritoryMap`. Brands: franchisorId 1 = Amazing Athletes, 16 = Little Medical School.
- `location.locationTerritories.outOfTerritory` and `location.territoryId` are not usable: Beth Tfiloh shows false and null there while marked OOT.
- YAU sets `outOfTerritory` on order lines automatically for unmarked venues outside the zip list, so those count as OOT too.

### Google access (2026-12-22)
- Service account `yau-service-account@yau-sheets.iam.gserviceaccount.com`, key in `data/google-service-account.json`. Sheets + Drive APIs enabled. `yau sheets-check` confirms edit access and tabs on all four spreadsheets.

## Step 3: transform and write
- Rules to reproduce (currently written as agent prompts; ask the Chief of Staff for exact text if needed): brand mapping (Little Medical School = LMS + Little Vet School; everything else = Amazing Athletes), retention cases, move-ups (age band in class code), abandoned-cart categories and recommendations, revenue by brand and program (now from `lineItemEvent.program`, not code prefixes), weekly History append.
- Write with a Google service account (`gspread`) to the same spreadsheets and tabs:
  - Sales Data - YAU Export `1_gSQ6ksN3TxDkKnRmH8Dmm4z2a-VJC9SCM0OQ-Wn8Tk` (Accounts, Classes, Retention, Move-ups, Abandoned Carts, History, Read me)
  - Class Schedule `1uxS_p5I5PEBwy49PLgZmyt2wDrt3PkcArLvpn5RdL4s`
  - Business Scorecard `1rJ1xag0ZPnUZYZ6Pw_6PWwewyoxEIA3NLkzrvRyfcYw` (Weekly Revenue)
  - Preserve owner-edited columns (Outreach status, Last reminder sent, Main contact).
- Append an OK/Failed row to the Chief of Staff Log `19OOO47O62OShO4BDbk8DGW6y0bzmv7XNvP7ZFkELhh4` (Log!A:H) after every run.
- Privacy: child first names only, parent name, email and phone. No medical, allergy, card or bank data.

### Step 3 progress (2026-12-22)
- `yau sync` builds all 8 tabs from a snapshot (`yau_sync/rules.py`) and writes them (`yau_sync/writer.py`). Default is side-by-side "(yau-sync)" copy tabs; `--live` writes the real tabs and the Read me "Last export" cell.
- Revenue now comes from payment dates (`orders.payments.created`), not order dates. Check: week ending 12/13 MTD = $10,715.60 vs YAU dashboard $10,686 (the old task had $6,955).
- Not done: Reminder history from Notifications History (kept from the sheet for now); Dashboard Revenue YTD column (blank).

## Step 4: schedule
Run in Docker on the home server (Christian also runs StashIQ there) with cron. Run nightly at about 3am ET, plus a refresh every hour if tokens don't rotate on their own. Run it in parallel with the old Chrome tasks for one week and compare outputs before retiring them.

**Schedule installed 2026-12-23** in Christian's crontab (from `deploy/yau-sync.cron`); output goes to `data/cron.log`. The system clock is already America/New_York (Ubuntu cron ignores `CRON_TZ`). The first logged run was made by hand on 12/23 as "yau-sync (side-by-side test)" in the Chief of Staff Log. Side-by-side week: 12/23–12/30. After that, add `--live` to the sync line, then retire the four Chrome tasks.

**Planned move (early January 2027):** yau-sync moves to a new computer bought just for YAU work. Follow `deploy/NEW-SERVER.md`. On the new computer: sign in fresh (don't copy `tokens.json`), then switch the cron jobs over in one step so the sheets are never written twice in one night.
