"""Deployment prep: provider URLs, concurrent item processing, data retention, login limits."""
import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from test_auth_api import PASSWORD, register_and_login

from app.core.config import async_database_url, settings, sync_database_url
from app.models.auth import AuditLog, RefreshToken, User
from app.models.source import DeadLetterTask, ExtractedRecord, ScrapingTask, Source
from app.modules.scraping import pipeline as pipeline_module
from app.modules.scraping.pipeline import PipelineOrchestrator, item_concurrency
from app.modules.scraping.retention import apply_retention

pytestmark = pytest.mark.integration
API = settings.API_V1_PREFIX


# --- provider URLs -------------------------------------------------------------

def test_database_urls_from_hosting_providers():
    # Render hands out postgres:// (or postgresql://) URLs; the app needs asyncpg + psycopg2 forms.
    assert async_database_url("postgres://u:p@dpg-1-a:5432/radar") == "postgresql+asyncpg://u:p@dpg-1-a:5432/radar"
    assert sync_database_url("postgres://u:p@dpg-1-a:5432/radar") == "postgresql://u:p@dpg-1-a:5432/radar"
    # External connections need TLS: libpq's sslmode becomes asyncpg's ssl, and back.
    assert async_database_url("postgresql://u:p@h/db?sslmode=require") == "postgresql+asyncpg://u:p@h/db?ssl=require"
    assert sync_database_url("postgresql+asyncpg://u:p@h/db?ssl=require") == "postgresql://u:p@h/db?sslmode=require"
    # Already-correct URLs are untouched, and passwords with special characters survive.
    assert async_database_url("postgresql+asyncpg://u:p%40ss@h:5433/db") == "postgresql+asyncpg://u:p%40ss@h:5433/db"


def test_celery_urls_default_to_redis_url():
    from app.core.config import Settings

    s = Settings(REDIS_URL="redis://red-abc:6379", CELERY_BROKER_URL="", CELERY_RESULT_BACKEND="",
                 DATABASE_URL="postgres://u:p@h/db", DATABASE_SYNC_URL="")
    assert s.CELERY_BROKER_URL == s.CELERY_RESULT_BACKEND == "redis://red-abc:6379"
    assert s.DATABASE_URL.startswith("postgresql+asyncpg://") and s.DATABASE_SYNC_URL.startswith("postgresql://")


def test_production_drops_dev_cors_defaults_but_refuses_explicit_localhost():
    from app.core.config import Settings

    base = dict(ENVIRONMENT="production", DEBUG=False, SECRET_KEY="x" * 40, DATABASE_URL="postgres://u:secret@h/db")
    assert Settings(**base).BACKEND_CORS_ORIGINS == []  # e.g. the worker, which sets no CORS at all
    assert Settings(**base, BACKEND_CORS_ORIGINS=["https://radar.vercel.app"]).BACKEND_CORS_ORIGINS == [
        "https://radar.vercel.app"
    ]
    with pytest.raises(ValueError, match="local origins"):
        Settings(**base, BACKEND_CORS_ORIGINS=["http://localhost:3000"])


# --- concurrent item processing --------------------------------------------------

def test_item_concurrency_setting():
    assert item_concurrency(Source(adapter_config={"item_concurrency": 6}, max_concurrency=2)) == 6
    assert item_concurrency(Source(adapter_config={}, max_concurrency=3)) == 3
    assert item_concurrency(Source(adapter_config={"item_concurrency": 500})) == pipeline_module.MAX_ITEM_CONCURRENCY
    assert item_concurrency(Source(adapter_config={"item_concurrency": "x"})) == 1


async def test_items_run_concurrently_up_to_the_limit(monkeypatch):
    running = peak = 0

    async def fake_item(self, run_id, source, adapter, item):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        if item == "boom":
            raise RuntimeError("bad item")
        return "CREATED"

    monkeypatch.setattr(PipelineOrchestrator, "_process_single_item", fake_item)
    source = Source(adapter_config={"item_concurrency": 3}, max_concurrency=1)
    orchestrator = PipelineOrchestrator.__new__(PipelineOrchestrator)
    outcomes = await orchestrator._process_items(uuid.uuid4(), source, None, ["a", "b", "c", "d", "e", "boom"])
    assert peak == 3  # parallel, but never more than the limit
    assert outcomes.count("CREATED") == 5 and outcomes.count("ERROR") == 1  # one failure doesn't stop the rest


# --- retention --------------------------------------------------------------------

async def test_retention_clears_old_data_and_keeps_recent(db, monkeypatch):
    monkeypatch.setattr(settings, "RAW_PAYLOAD_RETENTION_DAYS", 30)
    monkeypatch.setattr(settings, "SESSION_RETENTION_DAYS", 30)
    monkeypatch.setattr(settings, "DEAD_LETTER_RETENTION_DAYS", 90)
    monkeypatch.setattr(settings, "AUDIT_LOG_RETENTION_DAYS", 365)
    now = datetime.now(UTC)
    old, recent = now - timedelta(days=400), now - timedelta(days=1)

    async with db() as s:
        src = Source(slug="r", name="r", module_type="JOB", source_category="x", base_url="https://x",
                     collection_method="OFFICIAL_API", adapter_key="remotive_jobs", required_env_vars=[])
        user = User(email="ret@example.com", password_hash="x")
        s.add_all([src, user])
        await s.flush()
        s.add_all([
            ExtractedRecord(source_id=src.id, entity_type="JOB", source_url="https://x/1", content_hash="old",
                            raw_payload={"email": "someone@example.com"}, discovered_at=old),
            ExtractedRecord(source_id=src.id, entity_type="JOB", source_url="https://x/2", content_hash="new",
                            raw_payload={"title": "keep me"}, discovered_at=recent),
            RefreshToken(user_id=user.id, family_id=uuid.uuid4(), expires_at=old),
            RefreshToken(user_id=user.id, family_id=uuid.uuid4(), expires_at=now + timedelta(days=5)),
            AuditLog(action="old", created_at=old),
            AuditLog(action="new", created_at=recent),
        ])
        task = ScrapingTask(source_id=src.id, stage="FETCH", status="FAILED")
        s.add(task)
        await s.flush()
        s.add_all([
            DeadLetterTask(scraping_task_id=task.id, stage="FETCH", input_snapshot={}, error_type="x",
                           error_message="x", resolved_at=old),
            DeadLetterTask(scraping_task_id=task.id, stage="FETCH", input_snapshot={}, error_type="x",
                           error_message="x"),  # unresolved: kept however old
        ])
        await s.commit()

    counts = await apply_retention(sessionmaker=db, now=now)
    assert counts == {"raw_payloads_cleared": 1, "sessions_deleted": 1, "dead_letters_deleted": 1,
                      "audit_logs_deleted": 1}

    async with db() as s:
        records = {r.content_hash: r for r in (await s.scalars(select(ExtractedRecord))).all()}
        assert records["old"].raw_payload == {}  # emptied, but the hash stays for deduplication
        assert records["new"].raw_payload == {"title": "keep me"}
        assert await s.scalar(select(func.count(RefreshToken.id))) == 1
        assert [a.action for a in (await s.scalars(select(AuditLog))).all()] == ["new"]
        assert await s.scalar(select(func.count(DeadLetterTask.id))) == 1

    assert sum((await apply_retention(sessionmaker=db, now=now)).values()) == 0  # idempotent


async def test_retention_can_be_disabled(db, monkeypatch):
    for name in ("RAW_PAYLOAD_RETENTION_DAYS", "SESSION_RETENTION_DAYS", "DEAD_LETTER_RETENTION_DAYS",
                 "AUDIT_LOG_RETENTION_DAYS"):
        monkeypatch.setattr(settings, name, 0)
    async with db() as s:
        s.add(AuditLog(action="ancient", created_at=datetime.now(UTC) - timedelta(days=5000)))
        await s.commit()
    assert sum((await apply_retention(sessionmaker=db)).values()) == 0


# --- login limits -------------------------------------------------------------------

async def test_login_is_limited_per_account_even_with_changing_ips(client, monkeypatch):
    """Behind a proxy the client IP comes from X-Forwarded-For, which a caller can forge."""
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "LOGIN_RATE_LIMIT_PER_MINUTE", 2)
    email, _ = await register_and_login(client)
    codes = []
    for i in range(6):
        r = await client.post(f"{API}/auth/login", json={"email": email, "password": "wrong-password"},
                              headers={"X-Forwarded-For": f"203.0.113.{i}"})
        codes.append(r.status_code)
    assert 429 in codes  # the per-account limit applies although every attempt used a new IP
    blocked = await client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD},
                                headers={"X-Forwarded-For": "198.51.100.9"})
    assert blocked.status_code == 429
