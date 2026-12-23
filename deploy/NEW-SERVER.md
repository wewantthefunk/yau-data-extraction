# Moving yau-sync to the new YAU computer

Written 2026-12-23. The move is planned for early January 2027.

Today yau-sync runs from Christian's crontab on the current home computer. On the new computer we set it up from scratch, check it, then switch over in one step. The old computer stops running jobs at the moment the new one starts, so the sheets are never written twice in one night.

Leave the old computer running until the "Switch over" step. It keeps the sheets updated until then.

---

## 1. Set up the new computer

These steps assume Ubuntu 24.04. Any Linux that runs Docker works, but the package names may differ.

1. **Set the time zone to Eastern.** Ubuntu's cron ignores `CRON_TZ`, so the computer's own clock decides when jobs run.
   ```
   sudo timedatectl set-timezone America/New_York
   timedatectl            # should say America/New_York
   ```
2. **Install Docker, Docker Compose and cron.** Then let your user run Docker.
   ```
   sudo apt update
   sudo apt install -y docker.io docker-compose-v2 docker-buildx cron
   sudo usermod -aG docker $USER      # then log out and back in
   docker compose version             # should print a version
   systemctl is-active cron           # should print "active"
   ```
3. **Keep it awake.** Jobs run at 3:05am and every 6 hours. If the computer sleeps for more than 48 hours, YAU signs it out.
   ```
   sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
   ```
   Also set the BIOS to "power on after power loss", if it has that option.
4. **Check your user ID.** The container writes to `data/` as user ID 1000.
   ```
   id -u
   ```
   If this doesn't print `1000`, run `sudo chown -R 1000:1000 data` after step 2, and again any time you see "Permission denied" on `data/`.

## 2. Copy the project

Copy the project folder from the old computer. Copy the code and the Google key. **Don't copy the YAU sign-in** (`tokens.json`): the new computer signs in for itself and becomes its own trusted device.

On the **new** computer, replace `OLD` with the old computer's name or IP address:

```
mkdir -p ~/projects/python
rsync -av --exclude 'data/raw' --exclude 'data/tokens.json' --exclude 'data/cron.log' \
      --exclude '.pytest_cache' --exclude '__pycache__' \
      christian@OLD:/home/christian/projects/python/yau-sync ~/projects/python/
```

Then lock down the secrets:

```
cd ~/projects/python/yau-sync
chmod 700 data
chmod 600 data/google-service-account.json
[ -f .env ] && chmod 600 .env
ls -la data       # only google-service-account.json, no tokens.json
```

**What to copy:**
- `data/google-service-account.json` is the Google key. Copy it only over the network with rsync or scp. Don't email it, don't put it in Drive or Slack, and don't leave a copy on a USB stick.
- `.env`, if it exists, holds the YAU email and password. If there isn't one, `yau login` asks for them.
- `data/raw/` holds the nightly snapshots, which include parent contact details. They aren't needed; the new computer makes its own.

If you put the project somewhere other than `/home/christian/projects/python/yau-sync`, change the `YAU=` line in `deploy/yau-sync.cron` to match.

## 3. Build and test on the new computer

```
cd ~/projects/python/yau-sync
docker compose build yau
docker build --target test -t yau-sync:test . && docker run --rm yau-sync:test     # all tests should pass
```

## 4. Sign in to YAU

```
docker compose run --rm yau login       # the 2FA code comes by email
docker compose run --rm yau status      # signed_in yes, trusted_device yes
docker compose run --rm yau test        # one read-only call to YAU
```

The old computer stays signed in too. Each computer has its own session.

## 5. Check Google Sheets access, without writing anything

```
docker compose run --rm yau sheets-check                  # all four sheets: OK, can edit
docker compose run --rm yau sync --dry-run --no-log       # prints row counts and today's numbers
docker compose run --rm yau fall-moveups --dry-run --no-log
```

The dry-run numbers should match the last "yau-sync" line in the Chief of Staff Log, give or take a day of activity.

## 6. Switch over

Do this in the daytime, not near 3am.

1. **Check the sync line.** On the **old** computer, run `crontab -l`. The sync line there must match the one in `deploy/yau-sync.cron` on the new computer. Copy it across if it differs. After the test week it should end in `yau sync --live`.
2. **Stop the old computer's jobs.** On the **old** computer:
   ```
   crontab -r            # removes the crontab; yau-sync is the only thing in it
   crontab -l            # should say "no crontab"
   ```
   If other jobs have since been added to that crontab, run `crontab -e` instead and delete only the three yau-sync lines.
3. **Start the new computer's jobs.** On the **new** computer:
   ```
   cd ~/projects/python/yau-sync
   crontab -l 2>/dev/null | cat - deploy/yau-sync.cron | crontab -
   crontab -l            # three yau-sync jobs: nightly sync, 6-hour refresh, May 1 fall move-ups
   ```
4. **Run one real sync now,** so you don't have to wait for 3am to know it works:
   ```
   docker compose run --rm -T yau sync >> data/cron.log 2>&1; tail -20 data/cron.log
   ```
   The last line should be "Logged OK line to Chief of Staff Log.", and the Log tab should have a new OK row.

## 7. Check the next morning

- Look at `data/cron.log` on the new computer. You should see a refresh at 12:17am, a sync at 3:05am, and another refresh at 6:17am, with no errors.
- The Chief of Staff Log should have today's `yau-sync` OK row, and the Morning Brief should report it.

## 8. Clean up the old computer

Wait until the new computer has had at least two good nights. Then on the **old** computer:

```
cd /home/christian/projects/python/yau-sync
rm -f .env data/tokens.json data/google-service-account.json
rm -rf data/raw
```

You can also delete the whole `yau-sync` folder and the Docker images:

```
docker image rm yau-sync:latest yau-sync:test
```

**If the old computer is being sold, given away or reused by someone else,** also replace the Google key:
1. Go to Google Cloud console, project **yau-sheets**, IAM & Admin, Service accounts, `yau-service-account`, Keys.
2. Add a new JSON key and copy it to the new computer as `data/google-service-account.json` (`chmod 600`).
3. Run `docker compose run --rm yau sheets-check`.
4. Delete the old key.

If YAU's admin settings list trusted devices, remove the old computer from that list.

## 9. Update the agent

The Morning Brief instructions (`deploy/agent-instructions.md`) tell it to "check the home server". Change that wording to the new computer's name, and paste the updated text into the agent.

---

## If something goes wrong

- **Roll back.** If the new computer fails before step 8, reinstall the jobs on the old one, then remove them from the new one with `crontab -r`:
  ```
  cd /home/christian/projects/python/yau-sync && crontab deploy/yau-sync.cron
  ```
  The old computer's YAU sign-in may have expired if it's been off for more than 48 hours. If so, run `docker compose run --rm yau login` there.
- **"Permission denied" writing to `/data`:** see step 1.4. The container runs as user ID 1000.
- **Signed out, or "waiting for 2FA":** run `docker compose run --rm yau login`, then `docker compose run --rm yau sync`.
- **After any code change:** run `docker compose build yau`. Cron runs whatever image was last built and never rebuilds it.
