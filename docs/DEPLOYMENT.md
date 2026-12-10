# Deploying RADAR

There are two supported ways to run RADAR in production:

- **A. Vercel + Render (managed, recommended).** Vercel serves the Next.js frontend; Render runs
  the API, the Celery worker, Postgres (with daily backups) and Redis. Nothing to patch or back
  up yourself. Defined by `render.yaml`.
- **B. One Docker host (a VPS).** Everything runs from `docker-compose.prod.yml` behind Caddy,
  which handles HTTPS. Cheapest, but you look after the server, its updates and backups.

Day-to-day operations (deploying, rolling back, restoring, rotating secrets) are in
`docs/RUNBOOK.md`.

---

## A. Vercel + Render

```
browser ──https──> Vercel (Next.js) ──/api/v1/* rewrite──> Render: radar-api (FastAPI)
                                                              │
                         Render: radar-worker (Celery + beat) ─┼──> radar-db (Postgres)
                                                              └──> radar-redis (Key Value)
```

The browser only ever talks to the Vercel domain. Vercel forwards `/api/v1/*` to the API, so
sign-in cookies are first-party and the API needs no CORS settings.

| Render service | Type | Notes |
|---|---|---|
| `radar-api` | Web service (Docker) | Runs `alembic upgrade head && python -m app.cli seed` before every deploy |
| `radar-worker` | Background worker (Docker) | Celery worker **with the scheduler embedded (`-B`)**. Keep exactly one instance |
| `radar-db` | Postgres | Use a paid plan: the free plan expires after 30 days and has no backups |
| `radar-redis` | Key Value | Internal only, `noeviction` so queued crawls are never dropped |

All services are in Render's **Frankfurt** region, the closest to Nigeria.

### First deployment

1. **Push the repository to GitHub** (Render and Vercel both deploy from it).
2. **Render: create the Blueprint.** Dashboard → New → Blueprint → pick the repository. Render
   reads `render.yaml` and asks for the values marked `sync: false`:
   - `HTTP_USER_AGENT` (worker): how RADAR identifies itself to the sites it crawls. Use a real,
     reachable page and email, e.g. `RadarBot/1.0 (+https://your-site.vercel.app; you@example.com)`.
     OpenStreetMap's fair-use policy expects a way to contact you.
   - `GOOGLE_PLACES_API_KEY` (API and worker), `KAGGLE_KEY` and `KAGGLE_USERNAME` (worker),
     `SENTRY_DSN` (both): optional. Leave a key empty to turn that feature off.

   `SECRET_KEY` is generated for you. `DATABASE_URL` and `REDIS_URL` are wired automatically;
   the app derives the async and sync database URLs and the Celery URLs from them.
3. **Wait for the first deploy.** Then open `https://<radar-api>.onrender.com/api/v1/health/ready`;
   it should report `"ready": true` and `"environment": "production"`. The API's address is shown
   at the top of the `radar-api` page in Render.
4. **Create the first administrator** from the `radar-api` service's **Shell** tab in Render
   (the password is read from the environment, never from the command line):
   ```bash
   read -s RADAR_ADMIN_PASSWORD && export RADAR_ADMIN_PASSWORD   # at least 12 characters
   python -m app.cli create-admin --email you@example.com
   ```
5. **Vercel: import the same repository.**
   - **Root Directory:** `frontend`. The framework preset (Next.js) is detected.
   - **Environment variable:** `BACKEND_INTERNAL_URL` = the API address from step 3, e.g.
     `https://radar-api.onrender.com` (no trailing slash). It is read **at build time**, so
     redeploy the frontend if you ever change it.
   - Deploy, then sign in on the Vercel address with the administrator from step 4.
6. **Optional: your own domain.** Add it in Vercel (Settings → Domains). Nothing changes on Render.

### Updating

Push to `main`. Render deploys the API and worker after GitHub CI passes
(`autoDeployTrigger: checksPass`), running migrations first; Vercel deploys the frontend.
Running crawls are re-queued if the worker restarts mid-run, because tasks are acknowledged only
after they finish.

### Things to know

- **Costs.** The worker and the pre-deploy migration step need paid Render instance types, and
  the database needs a paid plan for backups. Check Render's and Vercel's pricing pages for
  current amounts.
- **One worker only.** The scheduler runs inside the worker. Scaling `radar-worker` above one
  instance would start every scheduled crawl twice. To add crawl capacity, raise its
  `--concurrency` or instance size instead, or split beat into its own service.
- **Client IPs.** Requests pass through Vercel and Render's load balancer, so the API reads the
  visitor's IP from `X-Forwarded-For` (`TRUST_PROXY_HEADERS=true`). Someone calling the Render
  URL directly can forge that header, so login is also limited per account, which doesn't
  depend on it.
- **Data retention** runs daily in the worker: raw crawl responses are emptied after 30 days,
  expired sessions deleted after 30 days, resolved failed tasks after 90, audit logs after 365.
  Change with `RAW_PAYLOAD_RETENTION_DAYS`, `SESSION_RETENTION_DAYS`,
  `DEAD_LETTER_RETENTION_DAYS`, `AUDIT_LOG_RETENTION_DAYS` (0 keeps forever).
- **Registration** stays off (`ALLOW_PUBLIC_REGISTRATION=false`). Remotive's terms forbid using
  their jobs to attract sign-ups, and Google data is for private use. Add users as an admin.

---

## B. One Docker host

Production runs with `docker-compose.prod.yml` on a single Docker host. Caddy terminates TLS
(automatic Let's Encrypt certificates) and is the only service with published ports.

```
internet ──443──> proxy (Caddy) ──/api/*──> backend (FastAPI, uvicorn workers)
                                └─ else ──> frontend (Next.js standalone)
backend / worker / beat / migrate ──> postgres, redis   (internal network only)
```

| Service    | Role                                                                      |
|------------|---------------------------------------------------------------------------|
| `migrate`  | One-off: `alembic upgrade head` + `python -m app.cli seed`, then exits     |
| `backend`  | API. Starts only after `migrate` succeeds                                  |
| `worker`   | Celery worker that executes scrape runs                                    |
| `beat`     | Celery beat: cron-scheduled runs, stale-run reaper, event status refresh. **Run exactly one.** |
| `frontend` | Next.js server                                                            |
| `proxy`    | Caddy: TLS, routing, security headers; hides `/docs` and `/openapi.json`  |

### First deployment

1. Point your domain's DNS at the host. Open ports 80 and 443.
2. Create the environment file and fill in real values:
   ```bash
   cp .env.production.example .env.production
   python -c "import secrets; print(secrets.token_urlsafe(48))"   # run once per secret
   ```
   `SECRET_KEY`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `SITE_ADDRESS`, `PUBLIC_ORIGIN`
   and `TLS_MODE` (your e-mail for Let's Encrypt) are required. The stack refuses to start
   without them, and the API refuses to start with unsafe values such as the default
   secret key, DEBUG on, or localhost CORS origins.
3. Build and start:
   ```bash
   docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build --wait
   ```
4. Create the first administrator. The password is read from the environment, never from
   the command line:
   ```bash
   export RADAR_ADMIN_PASSWORD='...'   # at least 12 characters
   docker compose -f docker-compose.prod.yml --env-file .env.production run --rm \
       -e RADAR_ADMIN_PASSWORD backend python -m app.cli create-admin --email you@example.com
   ```
5. Check health: `https://<your-domain>/api/v1/health/ready` should report
   `"ready": true` and `"environment": "production"`.

### Updating

```bash
git pull
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build --wait
```

`migrate` runs again first. Migrations are applied once, before new API and worker
containers start. Running scrapes are re-queued if a worker is replaced mid-run, because
tasks are acknowledged only after they finish.

## Observability

**Logs.** Every container writes one JSON object per line to stdout. Docker rotates them
(10 MB × 5 files); ship them with any collector (Loki/Promtail, Vector, Fluent Bit, CloudWatch).
Correlation fields:

| Field | Where | Use |
|---|---|---|
| `request_id` | API logs; echoed in the `X-Request-ID` response header | Find every line for one HTTP request. A well-formed incoming `X-Request-ID` is kept. |
| `run_id`, `source` | Pipeline logs in the worker | Follow one scrape run end to end |
| `task_id`, `task_name` | Worker logs | Match a Celery task to its logs |

Access logs come from the `radar.access` logger, with `http_route`, `http_status` and
`duration_ms` fields. Set `LOG_LEVEL=DEBUG` temporarily for more detail. In development,
logs are readable text; force either format with `LOG_FORMAT=json|text`.

**Metrics.** The API serves Prometheus metrics at `http://backend:8000/metrics` on the internal
network. Caddy never routes it publicly, and setting `METRICS_TOKEN` also requires a bearer token.
Example scrape job if Prometheus runs on the same Docker network:

```yaml
scrape_configs:
  - job_name: radar
    metrics_path: /metrics
    # authorization: { credentials: <METRICS_TOKEN> }
    static_configs: [{ targets: ["backend:8000"] }]
```

Suggested alerts:

| Alert | Expression (sketch) |
|---|---|
| No workers | `radar_workers_alive == 0` for 5m |
| Queue backing up | `radar_celery_queue_length > 20` for 15m |
| Source stale | `time() - radar_source_last_success_timestamp_seconds > 2 * <expected interval>` |
| Runs failing | `increase(radar_runs_finished_total{status="FAILED"}[1h]) > 3` |
| Dead letters growing | `radar_dead_letter_unresolved > 0` for 1h |
| Metrics can't read DB or broker | `radar_metrics_db_up == 0 or radar_metrics_broker_up == 0` |
| API errors | `sum(rate(radar_http_requests_total{status=~"5.."}[5m])) > 0.1` |
| API latency | `histogram_quantile(0.95, sum by (le) (rate(radar_http_request_duration_seconds_bucket[5m]))) > 1` |

**Errors.** Set `SENTRY_DSN` to send unhandled exceptions and `ERROR` logs from the API, worker
and beat to Sentry. Events are tagged with `component`, `environment`, `release`
(`APP_RELEASE`) and the log correlation IDs. Request bodies, cookies and auth headers are
never sent.

**Health.**
- `/api/v1/health/live` checks only that the API process is up. Container health checks use it.
- `/api/v1/health/ready` checks the database, Redis and the task broker (returning 503 if any is down) and reports `workers_alive`. Failure details are logged, not returned.

## Notes

- **Seeding** only creates missing roles, permissions and sources. It never creates users,
  changes passwords, or inserts sample data.
- **Self-service registration** is off in production unless `ALLOW_PUBLIC_REGISTRATION=true`.
  Accounts created that way are always `standard_user`.
- **Rebuild the frontend if the backend's internal address changes.** The Next.js proxy
  target is fixed at build time (`BACKEND_INTERNAL_URL`, default `http://backend:8000`).
  Browsers normally reach the API through Caddy's `/api/*` route anyway.
- **Local smoke test without a domain:** set `SITE_ADDRESS=radar.test`,
  `PUBLIC_ORIGIN=https://radar.test:8443`, `TLS_MODE=internal`, `HTTP_PORT=8080` and
  `HTTPS_PORT=8443`, then use `curl -k --resolve radar.test:8443:127.0.0.1 https://radar.test:8443/`.
- **Backups** on a single host are yours to run: see "Backups" in `docs/RUNBOOK.md`.
