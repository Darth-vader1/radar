"""
Data retention: keeps stored raw data and logs from growing forever.

Run daily by Celery beat. Each limit is a setting (days); 0 disables that rule.

* raw crawl responses (extracted_records.raw_payload) are emptied after RAW_PAYLOAD_RETENTION_DAYS.
  The row and its content hash stay, so deduplication and "refresh on change" keep working; only
  the copy of the source's response (which can hold contact details) is removed.
* expired or revoked sign-in sessions are deleted after SESSION_RETENTION_DAYS.
* resolved failed-task records are deleted after DEAD_LETTER_RETENTION_DAYS.
* audit log entries are deleted after AUDIT_LOG_RETENTION_DAYS.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import delete, or_, update

from app.core.config import settings
from app.database.session import AsyncSessionLocal
from app.models.auth import AuditLog, RefreshToken
from app.models.source import DeadLetterTask, ExtractedRecord

logger = logging.getLogger("radar.scraping.retention")


def _cutoff(now: datetime, days: int) -> Optional[datetime]:
    return now - timedelta(days=days) if days and days > 0 else None


async def apply_retention(
    sessionmaker: Callable = AsyncSessionLocal,
    now: Optional[datetime] = None,
) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    counts = {"raw_payloads_cleared": 0, "sessions_deleted": 0, "dead_letters_deleted": 0, "audit_logs_deleted": 0}

    async with sessionmaker() as db:
        if (cut := _cutoff(now, settings.RAW_PAYLOAD_RETENTION_DAYS)) is not None:
            result = await db.execute(
                update(ExtractedRecord)
                .where(ExtractedRecord.discovered_at < cut, ExtractedRecord.raw_payload != {})
                .values(raw_payload={})
            )
            counts["raw_payloads_cleared"] = result.rowcount or 0

        if (cut := _cutoff(now, settings.SESSION_RETENTION_DAYS)) is not None:
            result = await db.execute(
                delete(RefreshToken).where(or_(
                    RefreshToken.expires_at < cut,
                    RefreshToken.revoked_at < cut,
                    RefreshToken.used_at < cut,
                ))
            )
            counts["sessions_deleted"] = result.rowcount or 0

        if (cut := _cutoff(now, settings.DEAD_LETTER_RETENTION_DAYS)) is not None:
            result = await db.execute(
                delete(DeadLetterTask).where(DeadLetterTask.resolved_at.is_not(None), DeadLetterTask.resolved_at < cut)
            )
            counts["dead_letters_deleted"] = result.rowcount or 0

        if (cut := _cutoff(now, settings.AUDIT_LOG_RETENTION_DAYS)) is not None:
            result = await db.execute(delete(AuditLog).where(AuditLog.created_at < cut))
            counts["audit_logs_deleted"] = result.rowcount or 0

        await db.commit()

    if any(counts.values()):
        logger.info("Retention applied: %s", counts)
    return counts
