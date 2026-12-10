import html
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

logger = logging.getLogger("radar.jobs.jobicy")


@register_adapter("jobicy_jobs")
class JobicyJobsAdapter(SourceAdapter[NormalizedJob]):
    """
    Discovers remote tech, data, and engineering roles from Jobicy's public v2 API
    (https://jobicy.com/api/v2/remote-jobs).
    Zero API key required.
    """

    module_type = "JOB"
    collection_method = CollectionMethod.OFFICIAL_API
    required_env_vars = ()

    async def discover(self, query_params: dict[str, Any]) -> AsyncIterator[DiscoverySeed]:
        count = int(query_params.get("count") or self.source_config.get("count") or 50)
        industry = query_params.get("industry") or self.source_config.get("industry")
        url = f"https://jobicy.com/api/v2/remote-jobs?count={min(max(count, 1), 50)}"
        if industry:
            url = f"{url}&industry={industry}"
        yield DiscoverySeed(url=url, method="GET")

    async def extract(self, artifact: RawFetchArtifact) -> Tuple[list[ExtractedItem], list[DiscoverySeed]]:
        if artifact.status_code != 200:
            logger.warning("Jobicy API returned status %d", artifact.status_code)
            return [], []

        try:
            payload = json.loads(artifact.body_text)
            jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
        except json.JSONDecodeError as exc:
            logger.error("Failed parsing Jobicy JSON: %s", exc)
            return [], []

        items: List[ExtractedItem] = []
        for job in jobs:
            if not isinstance(job, dict):
                continue
            job_id = str(job.get("id") or "")
            title = job.get("jobTitle")
            url = job.get("url")
            if not job_id or not title or not url:
                continue

            items.append(
                ExtractedItem(
                    external_id=f"jobicy_{job_id}",
                    source_url=str(url),
                    raw_data=job,
                    discovered_at=datetime.now(timezone.utc),
                )
            )

        return items, []

    def normalize(self, item: ExtractedItem) -> NormalizedJob:
        raw = item.raw_data
        title = html.unescape(str(raw.get("jobTitle") or "")).strip()
        company_name = html.unescape(str(raw.get("companyName") or "Remote Employer")).strip()
        geo = html.unescape(str(raw.get("jobGeo") or "Worldwide Remote")).strip()
        location_text = f"{geo} (Remote)" if "remote" not in geo.lower() else geo

        desc = html_to_text(str(raw.get("jobDescription") or raw.get("jobExcerpt") or ""))

        pub_dt: Optional[datetime] = None
        pub_str = raw.get("pubDate")
        if isinstance(pub_str, str) and pub_str:
            try:
                pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=timezone.utc)
            except ValueError:
                pass

        return NormalizedJob(
            title=title,
            company_name=company_name,
            description=desc or title,
            location_text=location_text,
            country="Remote",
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
