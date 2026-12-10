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

logger = logging.getLogger("radar.jobs.ashby")


@register_adapter("ashby_boards")
class AshbyBoardsAdapter(SourceAdapter[NormalizedJob]):
    """
    Discovers tech vacancies from Ashby's public Job Board API
    (https://api.ashbyhq.com/posting-api/job-board/{company}).
    Used by modern AI, developer-tools, and cloud-native engineering teams.
    Zero API key required.
    """

    module_type = "JOB"
    collection_method = CollectionMethod.OFFICIAL_API
    required_env_vars = ()

    DEFAULT_BOARDS: List[str] = [
        "linear",
        "ramp",
        "replit",
        "supabase",
        "vanta",
        "elevenlabs",
    ]

    async def discover(self, query_params: dict[str, Any]) -> AsyncIterator[DiscoverySeed]:
        boards = (
            query_params.get("board_tokens")
            or self.source_config.get("board_tokens")
            or self.DEFAULT_BOARDS
        )
        for board in boards:
            yield DiscoverySeed(
                url=f"https://api.ashbyhq.com/posting-api/job-board/{board}",
                method="GET",
                cursor_metadata={"company_token": board},
            )

    async def extract(self, artifact: RawFetchArtifact) -> Tuple[list[ExtractedItem], list[DiscoverySeed]]:
        if artifact.status_code != 200:
            logger.warning("Ashby API returned status %d for %s", artifact.status_code, artifact.final_url)
            return [], []

        try:
            payload = json.loads(artifact.body_text)
            jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
        except json.JSONDecodeError as exc:
            logger.error("Failed parsing Ashby JSON: %s", exc)
            return [], []

        company_token = str(artifact.seed.cursor_metadata.get("company_token", "company"))
        company_name = company_token.replace("-", " ").title()

        items: List[ExtractedItem] = []
        for job in jobs:
            if not isinstance(job, dict):
                continue
            job_id = str(job.get("id") or "")
            title = job.get("title")
            if not job_id or not title:
                continue

            url = job.get("jobUrl") or job.get("applyUrl") or f"https://jobs.ashbyhq.com/{company_token}/{job_id}"
            items.append(
                ExtractedItem(
                    external_id=f"ashby_{company_token}_{job_id}",
                    source_url=str(url),
                    raw_data={
                        **job,
                        "company_name": company_name,
                        "company_token": company_token,
                    },
                    discovered_at=datetime.now(timezone.utc),
                )
            )

        return items, []

    def normalize(self, item: ExtractedItem) -> NormalizedJob:
        raw = item.raw_data
        company_name = str(raw.get("company_name") or "Tech Employer").strip()
        title = str(raw.get("title") or "").strip()

        location_text = str(raw.get("location") or "").strip() or None
        is_remote = bool(raw.get("isRemote"))
        if is_remote and location_text and "remote" not in location_text.lower():
            location_text = f"{location_text} (Remote)"
        elif is_remote and not location_text:
            location_text = "Remote"

        desc_plain = str(raw.get("descriptionPlain") or "").strip()
        if not desc_plain:
            desc_plain = html_to_text(str(raw.get("descriptionHtml") or ""))

        pub_dt: Optional[datetime] = None
        pub_str = raw.get("publishedAt")
        if isinstance(pub_str, str) and pub_str:
            try:
                pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
            except ValueError:
                pass

        country: Optional[str] = "Remote" if is_remote else None
        city: Optional[str] = None
        if location_text:
            loc_lower = location_text.lower()
            if "lagos" in loc_lower or "nigeria" in loc_lower:
                country = "Nigeria"
                if "lagos" in loc_lower:
                    city = "Lagos"

        apply_url = str(raw.get("jobUrl") or raw.get("applyUrl") or item.source_url)

        return NormalizedJob(
            title=title,
            company_name=company_name,
            description=desc_plain or title,
            location_text=location_text,
            city=city,
            country=country,
            application_url=apply_url,
            published_at=pub_dt,
        )

    def validate(self, normalized: NormalizedJob) -> ValidationOutcome[NormalizedJob]:
        errors = []
        if not normalized.title or len(normalized.title) < 2:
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
