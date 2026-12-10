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

logger = logging.getLogger("radar.jobs.lever")


@register_adapter("lever_postings")
class LeverPostingsAdapter(SourceAdapter[NormalizedJob]):
    """
    Discovers tech vacancies from public Lever Postings API endpoints
    (https://api.lever.co/v0/postings/{company}?mode=json).
    Zero API key required.
    """

    module_type = "JOB"
    collection_method = CollectionMethod.OFFICIAL_API
    required_env_vars = ()

    DEFAULT_COMPANIES: List[str] = [
        "palantir",
        "spotify",
        "mistral",
        "plaid",
        "paystack",
    ]

    async def discover(self, query_params: dict[str, Any]) -> AsyncIterator[DiscoverySeed]:
        companies = (
            query_params.get("companies")
            or self.source_config.get("companies")
            or self.DEFAULT_COMPANIES
        )
        for slug in companies:
            yield DiscoverySeed(
                url=f"https://api.lever.co/v0/postings/{slug}?mode=json",
                method="GET",
                cursor_metadata={"company_slug": slug},
            )

    async def extract(self, artifact: RawFetchArtifact) -> Tuple[list[ExtractedItem], list[DiscoverySeed]]:
        if artifact.status_code != 200:
            logger.warning("Lever API returned status %d for %s", artifact.status_code, artifact.final_url)
            return [], []

        try:
            postings = json.loads(artifact.body_text)
            if not isinstance(postings, list):
                return [], []
        except json.JSONDecodeError as exc:
            logger.error("Failed parsing Lever JSON: %s", exc)
            return [], []

        company_slug = str(artifact.seed.cursor_metadata.get("company_slug", "company"))
        company_name = company_slug.replace("-", " ").title()

        items: List[ExtractedItem] = []
        for posting in postings:
            if not isinstance(posting, dict):
                continue
            job_id = str(posting.get("id") or "")
            title = posting.get("text")
            if not job_id or not title:
                continue

            apply_url = posting.get("hostedUrl") or posting.get("applyUrl") or f"https://jobs.lever.co/{company_slug}/{job_id}"
            items.append(
                ExtractedItem(
                    external_id=f"lever_{company_slug}_{job_id}",
                    source_url=apply_url,
                    raw_data={
                        **posting,
                        "company_name": company_name,
                        "company_slug": company_slug,
                    },
                    discovered_at=datetime.now(timezone.utc),
                )
            )

        return items, []

    def normalize(self, item: ExtractedItem) -> NormalizedJob:
        raw = item.raw_data
        company_name = str(raw.get("company_name") or "Tech Employer").strip()
        title = str(raw.get("text") or "").strip()

        raw_cats = raw.get("categories")
        categories: dict[str, Any] = raw_cats if isinstance(raw_cats, dict) else {}
        location_text = str(categories.get("location") or "").strip() or None
        workplace_type = str(raw.get("workplaceType") or "").strip().lower()
        if workplace_type == "remote" and location_text and "remote" not in location_text.lower():
            location_text = f"{location_text} (Remote)"
        elif workplace_type == "remote" and not location_text:
            location_text = "Remote"

        desc_plain = str(raw.get("descriptionPlain") or "").strip()
        if not desc_plain:
            desc_plain = html_to_text(str(raw.get("description") or ""))

        lists = raw.get("lists")
        if isinstance(lists, list) and lists:
            sections = [desc_plain] if desc_plain else []
            for section in lists:
                if isinstance(section, dict):
                    heading = str(section.get("text") or "").strip()
                    body = html_to_text(str(section.get("content") or ""))
                    if heading or body:
                        sections.append(f"{heading}\n{body}".strip())
            desc_plain = "\n\n".join(s for s in sections if s)

        pub_dt: Optional[datetime] = None
        created_at = raw.get("createdAt")
        if isinstance(created_at, (int, float)) and created_at > 0:
            try:
                pub_dt = datetime.fromtimestamp(created_at / 1000.0, tz=timezone.utc)
            except (ValueError, OSError, OverflowError):
                pass

        city: Optional[str] = None
        country: Optional[str] = None
        if location_text:
            loc_lower = location_text.lower()
            if "lagos" in loc_lower or "nigeria" in loc_lower:
                country = "Nigeria"
                if "lagos" in loc_lower:
                    city = "Lagos"
            elif "remote" in loc_lower:
                country = "Remote"

        apply_url = str(raw.get("hostedUrl") or raw.get("applyUrl") or item.source_url)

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
