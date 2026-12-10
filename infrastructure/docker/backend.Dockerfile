# One image for every backend role: API, Celery worker, Celery beat and the migrate job.
# Build context: repository root.

# ---- build: install production dependencies into an isolated virtualenv ----
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
# Exact versions from the lockfile (how to regenerate: docs/DEVELOPMENT.md).
COPY backend/requirements.lock /tmp/requirements.lock
RUN pip install --no-deps -r /tmp/requirements.lock

# ---- runtime ----
FROM python:3.12-slim AS runtime
# Set by the release workflow to the git tag; shown in Sentry events and radar_build_info.
ARG APP_RELEASE=""
ENV APP_RELEASE=$APP_RELEASE \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    WEB_CONCURRENCY=2 \
    PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus

RUN groupadd --system radar && useradd --system --gid radar --home-dir /app --shell /usr/sbin/nologin radar

WORKDIR /app
COPY --from=build /opt/venv /opt/venv
# Only what runs in production: no tests, no local virtualenvs, no .env files.
COPY --chown=radar:radar backend/app ./app
COPY --chown=radar:radar backend/workers ./workers
COPY --chown=radar:radar backend/alembic ./alembic
COPY --chown=radar:radar backend/alembic.ini ./alembic.ini

USER radar
EXPOSE 8000

# Liveness of the API process. Worker/beat containers override this in compose.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/v1/health/live', timeout=4)" || exit 1

# Metrics from all uvicorn worker processes are aggregated through PROMETHEUS_MULTIPROC_DIR,
# which must start empty on every container start.
# --proxy-headers: trust X-Forwarded-* from the reverse proxy in front (Caddy on a single host,
# or the platform's load balancer on Render).
# PORT: set by platforms such as Render; 8000 otherwise.
CMD ["sh", "-c", "rm -rf \"$PROMETHEUS_MULTIPROC_DIR\" && mkdir -p \"$PROMETHEUS_MULTIPROC_DIR\" && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY} --proxy-headers --forwarded-allow-ips='*' --no-server-header"]
