import json
import logging
from datetime import datetime, timezone
from typing import Any, AsyncIterator, List, Optional, Tuple

from app.core.text import html_to_text
from app.modules.jobs.adapters.greenhouse import NormalizedJob
from app.modules.scraping.adapter_base import (
    CollectionMethod,
    DiscoverySeed,
    ExtractedItem,
    RawFetchArtifact,
    SourceAdapter,
    ValidationOutcome,
)
from app.modules.scraping.registry import register_adapter

logger = logging.getLogger("radar.jobs.arbeitnow")


@register_adapter("arbeitnow_jobs")
class ArbeitnowJobsAdapter(SourceAdapter[NormalizedJob]):
    """
    Discovers EMEA, remote, and visa-sponsored tech jobs from Arbeitnow's public API
    (https://www.arbeitnow.com/api/job-board-api).
    Zero API key required.
    """

    module_type = "JOB"
    collection_method = CollectionMethod.OFFICIAL_API
    required_env_vars = ()

    async def discover(self, query_params: dict[str, Any]) -> AsyncIterator[DiscoverySeed]:
        max_pages = min(int(query_params.get("max_pages") or self.source_config.get("max_pages") or 2), 5)
        for page in range(1, max_pages + 1):
            yield DiscoverySeed(
                url=f"https://www.arbeitnow.com/api/job-board-api?page={page}",
                method="GET",
                cursor_metadata={"page": page},
            )

    async def extract(self, artifact: RawFetchArtifact) -> Tuple[list[ExtractedItem], list[DiscoverySeed]]:
        if artifact.status_code != 200:
            logger.warning("Arbeitnow API returned status %d", artifact.status_code)
            return [], []

        try:
            payload = json.loads(artifact.body_text)
            jobs = payload.get("data", []) if isinstance(payload, dict) else []
        except json.JSONDecodeError as exc:
            logger.error("Failed parsing Arbeitnow JSON: %s", exc)
            return [], []

        items: List[ExtractedItem] = []
        for job in jobs:
            if not isinstance(job, dict):
                continue
            slug = str(job.get("slug") or "")
            title = job.get("title")
            url = job.get("url")
            if not slug or not title or not url:
                continue

            items.append(
                ExtractedItem(
                    external_id=f"arbeitnow_{slug}",
                    source_url=str(url),
                    raw_data=job,
                    discovered_at=datetime.now(timezone.utc),
                )
            )

        return items, []

    def normalize(self, item: ExtractedItem) -> NormalizedJob:
        raw = item.raw_data
        title = str(raw.get("title") or "").strip()
        company_name = str(raw.get("company_name") or "EMEA Employer").strip()
        location = str(raw.get("location") or "").strip()
        is_remote = bool(raw.get("remote"))

        location_text: Optional[str]
        if is_remote and location and "remote" not in location.lower():
            location_text = f"{location} (Remote)"
        elif is_remote:
            location_text = "Remote"
        else:
            location_text = location or None

        tags = raw.get("tags") if isinstance(raw.get("tags"), list) else []
        desc = html_to_text(str(raw.get("description") or ""))
        if tags:
            tag_line = "Tags: " + ", ".join(str(t) for t in tags if t)
            desc = f"{desc}\n\n{tag_line}".strip() if desc else tag_line

        pub_dt: Optional[datetime] = None
        created_at = raw.get("created_at")
        if isinstance(created_at, (int, float)) and created_at > 0:
            try:
                pub_dt = datetime.fromtimestamp(created_at, tz=timezone.utc)
            except (ValueError, OSError, OverflowError):
                pass

        return NormalizedJob(
            title=title,
            company_name=company_name,
            description=desc or title,
            location_text=location_text,
            country="Remote" if is_remote else None,
            application_url=str(raw.get("url") or item.source_url),
            published_at=pub_dt,
        )

    def validate(self, normalized: NormalizedJob) -> ValidationOutcome[NormalizedJob]:
        errors = []
        if not normalized.title:
            errors.append("Job title is required.")
        if not normalized.company_name:
            errors.append("Company name is required.")
        if not normalized.application_url or not normalized.application_url.startswith("http"):
            errors.append("Valid application URL is required.")
        return ValidationOutcome(
            is_valid=len(errors) == 0,
            record=normalized if len(errors) == 0 else None,
            errors=errors,
        )
