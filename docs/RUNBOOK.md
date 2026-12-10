# RADAR runbook

What to do when something needs doing in production. Setup is in `docs/DEPLOYMENT.md`; this
assumes the Vercel + Render deployment, with notes for a single Docker host where it differs.

## Health at a glance

- `https://<radar-api>.onrender.com/api/v1/health/ready`: database, Redis, broker and
  `workers_alive`. Anything other than `"ready": true` with `workers_alive >= 1` needs a look.
- In the app: **Data Sources** shows each source's live run, last result and next run.
  **Analytics → Source health** shows success rates, durations and stuck failed tasks.
- Render dashboard → each service → **Logs** (JSON lines; search by `run_id`, `request_id`).

## Deploy

Push to `main`. Render waits for GitHub CI, runs migrations (`preDeployCommand`), then switches
the API and worker over. Vercel builds the frontend. Watch the `radar-api` **Events** tab: a
failed migration stops the deploy and leaves the previous version running.

**Single host:** `git pull && docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build --wait`.

## Roll back

1. **Code only (no new migration in the release):** Render → service → **Events** → pick the
   last good deploy → **Rollback**. Do both `radar-api` and `radar-worker`. In Vercel, promote the
   previous deployment (Deployments → ⋯ → Promote to Production).
2. **The release added a migration:** first check whether the new code's migration is safe to
   keep (most only add columns or tables, which older code ignores; this is true of every
   migration so far). If it is, roll back the code as above and leave the database alone.
   If it isn't, downgrade from the API's **Shell** before rolling back the code:
   ```bash
   alembic history | head          # find the revision you're going back to
   alembic downgrade <revision>
   ```
   Restoring a backup (below) is the last resort, since it loses data written since then.

## Backups and restore

**Render:** paid Postgres plans take daily backups automatically, plus point-in-time recovery on
higher plans. Restore from `radar-db` → **Recovery**. Render restores into a **new** database;
then point both services' `DATABASE_URL` at it (or rename) and redeploy.
Test this once before you rely on it: restore into a new database, check the row counts, delete it.

Taking your own copy (e.g. before a risky change), from your computer (needs PostgreSQL
client tools of the same major version or newer, 16+):
1. `radar-db` → **Access Control**: temporarily allow your IP (`render.yaml` keeps it private).
2. Copy the **External Database URL** from `radar-db` → Info, then:
   ```bash
   pg_dump "<external-database-url>" --format=custom --file=radar-$(date +%F).dump
   ```
3. Remove your IP from Access Control again.

Restore a dump the same way with
`pg_restore --clean --if-exists --no-owner -d "<external-database-url>" radar-YYYY-MM-DD.dump`.
The app image itself has no `pg_dump`.

**Single host:** schedule `docker compose -f docker-compose.prod.yml exec -T postgres pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB" > backups/radar-$(date +%F).dump`
daily (cron) and copy the files off the server.

## Crawls

- **A run is stuck:** Data Sources → **Stop**. Runs that stay RUNNING past the time limit are
  failed automatically by the reaper every 5 minutes.
- **A source keeps failing:** Analytics → Source health shows the last error. Disable it with the
  power button while you investigate, so its schedule stops.
- **Failed tasks pile up:** Discovery Tasks lists the failed-task queue; retry them there once
  the cause is fixed. Resolved entries are deleted after 90 days.
- **Nothing runs on schedule:** check `workers_alive` in `/health/ready`. The scheduler lives in
  `radar-worker`; if it's down, restart it from Render. Make sure there is only one instance.
- **Google Places:** runs only by hand. To remove everything it stored: Settings → Integrations
  → **Remove all Google data**.

## Accounts

- **Add a user:** registration is off. A user can't sign up, so create them with
  `python -m app.cli create-admin --email ...` (super admin) from the API Shell, or have a super
  admin promote an existing account in Settings → Users.
- **Someone left or an account may be compromised:** Settings → Users → **Deactivate**. That
  signs them out everywhere at once.
- **Locked out of the only admin account:** from the API Shell,
  `read -s RADAR_ADMIN_PASSWORD && export RADAR_ADMIN_PASSWORD && python -m app.cli create-admin --email you@example.com --reset-password`.

## Rotate secrets

- **`SECRET_KEY`** (signs sign-in tokens): Render → Environment Groups → `radar-shared` → edit
  `SECRET_KEY` (generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`),
  save, then redeploy both services. Everyone is signed out and signs in again.
- **Database or Redis password:** rotate in Render (`radar-db` / `radar-redis` → Info); the
  connection strings update and services redeploy.
- **Google, Kaggle, Sentry keys:** create the new key with the provider, update it on the
  service(s) in Render, redeploy, then revoke the old key with the provider.
- **A key was exposed (e.g. committed):** revoke it with the provider first, then rotate as above.
  Removing it from git history is not enough: assume it's been copied.

## Data retention

Runs daily in the worker (`tasks.apply_retention`): raw crawl responses emptied after 30 days,
expired sessions deleted after 30 days, resolved failed tasks after 90, audit logs after 365.
Adjust with the `*_RETENTION_DAYS` settings; 0 keeps forever.

## Repairs

- **Job descriptions show HTML or jobs lack skills** (e.g. after an adapter change):
  `python -m app.cli clean-jobs` from the API Shell converts stored HTML to text and re-extracts
  skills. Safe to run repeatedly.
- **Default sources, roles or permissions missing:** `python -m app.cli seed` (also runs on
  every deploy). It only adds what's missing.
