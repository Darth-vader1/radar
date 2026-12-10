import json
import logging
from datetime import datetime, time, timezone
from typing import Any, AsyncIterator, List, Optional, Tuple

from app.modules.events.adapters.devpost import NormalizedEvent
from app.modules.scraping.adapter_base import (
    CollectionMethod,
    DiscoverySeed,
    ExtractedItem,
    RawFetchArtifact,
    SourceAdapter,
    ValidationOutcome,
)
from app.modules.scraping.registry import register_adapter

logger = logging.getLogger("radar.events.confs_tech")

_TOPIC_MAP = {
    "javascript": "web-dev",
    "typescript": "web-dev",
    "python": "ai",
    "data": "data-science",
    "devops": "cloud",
    "security": "cybersecurity",
    "android": "mobile-dev",
    "ios": "mobile-dev",
}


def _parse_iso_date(val: Any, end_of_day: bool = False) -> Optional[datetime]:
    if not isinstance(val, str) or not val.strip():
        return None
    try:
        parsed = datetime.strptime(val.strip()[:10], "%Y-%m-%d").date()
        t = time(23, 59, 59) if end_of_day else time(0, 0, 0)
        return datetime.combine(parsed, t, tzinfo=timezone.utc)
    except ValueError:
        return None


@register_adapter("confs_tech_events")
class ConfsTechEventsAdapter(SourceAdapter[NormalizedEvent]):
    """
    Discovers upcoming global developer conferences from the open-source Confs.tech
    JSON dataset (https://github.com/tech-conferences/conference-data).
    Zero API key required.
    """

    module_type = "EVENT"
    collection_method = CollectionMethod.OFFICIAL_API
    required_env_vars = ()

    DEFAULT_TOPICS: List[str] = ["python", "javascript", "data", "devops", "security"]

    async def discover(self, query_params: dict[str, Any]) -> AsyncIterator[DiscoverySeed]:
        year = int(query_params.get("year") or self.source_config.get("year") or datetime.now(timezone.utc).year)
        topics = query_params.get("topics") or self.source_config.get("topics") or self.DEFAULT_TOPICS
        base = "https://raw.githubusercontent.com/tech-conferences/conference-data/main/conferences"
        for topic in topics:
            yield DiscoverySeed(
                url=f"{base}/{year}/{topic}.json",
                method="GET",
                cursor_metadata={"topic": topic, "year": year},
            )

    async def extract(self, artifact: RawFetchArtifact) -> Tuple[list[ExtractedItem], list[DiscoverySeed]]:
        if artifact.status_code != 200:
            logger.warning("Confs.tech returned status %d for %s", artifact.status_code, artifact.final_url)
            return [], []

        try:
            confs = json.loads(artifact.body_text)
            if not isinstance(confs, list):
                return [], []
        except json.JSONDecodeError as exc:
            logger.error("Failed parsing Confs.tech JSON: %s", exc)
            return [], []

        topic = str(artifact.seed.cursor_metadata.get("topic", "general"))
        now = datetime.now(timezone.utc)
        items: List[ExtractedItem] = []

        for conf in confs:
            if not isinstance(conf, dict):
                continue
            name = conf.get("name")
            url = conf.get("url")
            if not name or not url:
                continue

            # Skip conferences that already ended
            end_dt = _parse_iso_date(conf.get("endDate"), end_of_day=True)
            if end_dt and end_dt < now:
                continue

            slug_key = f"{name}_{conf.get('startDate', '')}".lower().replace(" ", "_")[:120]
            items.append(
                ExtractedItem(
                    external_id=f"confstech_{topic}_{slug_key}",
                    source_url=str(url),
                    raw_data={**conf, "_topic": topic},
                    discovered_at=now,
                )
            )

        return items, []

    def normalize(self, item: ExtractedItem) -> NormalizedEvent:
        raw = item.raw_data
        name = str(raw.get("name") or "").strip()
        url = str(raw.get("url") or item.source_url).strip()
        topic = str(raw.get("_topic") or "general").lower()

        city = str(raw.get("city") or "").strip() or None
        country = str(raw.get("country") or "").strip() or None
        is_online = bool(raw.get("online"))

        if is_online and (city or country):
            delivery_mode = "HYBRID"
            location_text = ", ".join(p for p in [city, country] if p) + " & Online"
        elif is_online:
            delivery_mode = "VIRTUAL"
            location_text = "Online (Worldwide)"
        else:
            delivery_mode = "PHYSICAL"
            location_text = ", ".join(p for p in [city, country] if p) or "See event website"

        start_dt = _parse_iso_date(raw.get("startDate"), end_of_day=False)
        end_dt = _parse_iso_date(raw.get("endDate"), end_of_day=True) or start_dt
        cfp_end = _parse_iso_date(raw.get("cfpEndDate"), end_of_day=True)

        desc_parts = [f"Developer conference ({topic.title()}): {name}. Location: {location_text}."]
        if raw.get("cfpUrl"):
            desc_parts.append(f"Call for Proposals: {raw['cfpUrl']}")
        if raw.get("offersSignLanguageOrCC"):
            desc_parts.append("Offers sign language or closed captions.")

        mapped_cat = _TOPIC_MAP.get(topic, "other")

        return NormalizedEvent(
            name=name,
            organizer=f"{name} Organizers",
            description=" ".join(desc_parts),
            event_type="CONFERENCE",
            delivery_mode=delivery_mode,
            location_text=location_text,
            city=city,
            country=country,
            registration_url=url,
            event_website=url,
            registration_deadline=cfp_end or start_dt,
            start_date=start_dt,
            end_date=end_dt,
            prize_summary=None,
            has_cash_prizes=False,
            is_free_participation=False,
            student_eligible=True,
            international_eligible=True,
            source_platform="confs_tech",
            source_url=url,
            themes=[mapped_cat, topic],
        )

    def validate(self, normalized: NormalizedEvent) -> ValidationOutcome[NormalizedEvent]:
        errors = []
        if not normalized.name or len(normalized.name) < 2:
            errors.append("Conference name is required.")
        if not normalized.registration_url or not normalized.registration_url.startswith("http"):
            errors.append("Valid conference URL is required.")
        return ValidationOutcome(
            is_valid=len(errors) == 0,
            record=normalized if len(errors) == 0 else None,
            errors=errors,
        )
