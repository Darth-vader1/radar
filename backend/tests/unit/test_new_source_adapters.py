import json
from datetime import datetime, timedelta, timezone

import pytest

from app.modules.events.adapters.confs_tech import ConfsTechEventsAdapter
from app.modules.jobs.adapters.arbeitnow import ArbeitnowJobsAdapter
from app.modules.jobs.adapters.ashby import AshbyBoardsAdapter
from app.modules.jobs.adapters.jobicy import JobicyJobsAdapter
from app.modules.jobs.adapters.lever import LeverPostingsAdapter
from app.modules.scraping.adapter_base import (
    DiscoverySeed,
    RateLimitPolicy,
    RawFetchArtifact,
)


def _artifact(url: str, payload: object, meta: dict | None = None, status: int = 200) -> RawFetchArtifact:
    return RawFetchArtifact(
        seed=DiscoverySeed(url=url, cursor_metadata=meta or {}),
        final_url=url,
        status_code=status,
        content_type="application/json",
        body_text=json.dumps(payload),
        fetched_at=datetime.now(timezone.utc),
        response_headers={"content-type": "application/json"},
    )


@pytest.mark.asyncio
async def test_lever_adapter_extract_and_normalize():
    adapter = LeverPostingsAdapter(source_config={"companies": ["paystack"]}, rate_policy=RateLimitPolicy())
    seeds = [s async for s in adapter.discover({})]
    assert len(seeds) == 1
    assert seeds[0].url == "https://api.lever.co/v0/postings/paystack?mode=json"

    artifact = _artifact(
        seeds[0].url,
        [
            {
                "id": "abc-123",
                "text": "Senior Backend Engineer",
                "categories": {"location": "Lagos, Nigeria"},
                "workplaceType": "remote",
                "descriptionPlain": "Build payment APIs with Python and FastAPI.",
                "hostedUrl": "https://jobs.lever.co/paystack/abc-123",
                "createdAt": 1765000000000,
            }
        ],
        meta={"company_slug": "paystack"},
    )
    items, next_seeds = await adapter.extract(artifact)
    assert next_seeds == []
    assert len(items) == 1

    norm = adapter.normalize(items[0])
    outcome = adapter.validate(norm)
    assert outcome.is_valid is True
    assert norm.company_name == "Paystack"
    assert norm.city == "Lagos"
    assert norm.country == "Nigeria"
    assert "(Remote)" in (norm.location_text or "")


@pytest.mark.asyncio
async def test_ashby_adapter_extract_and_normalize():
    adapter = AshbyBoardsAdapter(source_config={"board_tokens": ["linear"]}, rate_policy=RateLimitPolicy())
    seeds = [s async for s in adapter.discover({})]
    assert seeds[0].url == "https://api.ashbyhq.com/posting-api/job-board/linear"

    artifact = _artifact(
        seeds[0].url,
        {
            "jobs": [
                {
                    "id": "ash-1",
                    "title": "Staff Infrastructure Engineer",
                    "location": "Europe",
                    "isRemote": True,
                    "descriptionPlain": "Scale distributed Postgres and TypeScript services.",
                    "jobUrl": "https://jobs.ashbyhq.com/linear/ash-1",
                    "publishedAt": "2026-11-01T10:00:00Z",
                }
            ]
        },
        meta={"company_token": "linear"},
    )
    items, _ = await adapter.extract(artifact)
    assert len(items) == 1

    norm = adapter.normalize(items[0])
    outcome = adapter.validate(norm)
    assert outcome.is_valid is True
    assert norm.company_name == "Linear"
    assert norm.country == "Remote"
    assert norm.published_at is not None


@pytest.mark.asyncio
async def test_jobicy_adapter_extract_and_normalize():
    adapter = JobicyJobsAdapter(source_config={"count": 25}, rate_policy=RateLimitPolicy())
    seeds = [s async for s in adapter.discover({})]
    assert "count=25" in seeds[0].url

    artifact = _artifact(
        seeds[0].url,
        {
            "jobs": [
                {
                    "id": 991,
                    "jobTitle": "Python &amp; AI Engineer",
                    "companyName": "Acme Cloud",
                    "jobGeo": "Anywhere",
                    "jobDescription": "<p>Work with FastAPI and LLMs.</p>",
                    "url": "https://jobicy.com/jobs/991",
                    "pubDate": "2026-11-10T09:00:00Z",
                }
            ]
        },
    )
    items, _ = await adapter.extract(artifact)
    assert len(items) == 1

    norm = adapter.normalize(items[0])
    outcome = adapter.validate(norm)
    assert outcome.is_valid is True
    assert norm.title == "Python & AI Engineer"
    assert norm.country == "Remote"


@pytest.mark.asyncio
async def test_arbeitnow_adapter_extract_and_normalize():
    adapter = ArbeitnowJobsAdapter(source_config={"max_pages": 2}, rate_policy=RateLimitPolicy())
    seeds = [s async for s in adapter.discover({})]
    assert len(seeds) == 2

    artifact = _artifact(
        seeds[0].url,
        {
            "data": [
                {
                    "slug": "devops-engineer-berlin",
                    "title": "DevOps Engineer",
                    "company_name": "EuroTech GmbH",
                    "location": "Berlin",
                    "remote": True,
                    "tags": ["Docker", "Kubernetes"],
                    "description": "<p>Manage cloud infrastructure.</p>",
                    "url": "https://www.arbeitnow.com/view/devops-engineer-berlin",
                    "created_at": 1765000000,
                }
            ]
        },
    )
    items, _ = await adapter.extract(artifact)
    assert len(items) == 1

    norm = adapter.normalize(items[0])
    outcome = adapter.validate(norm)
    assert outcome.is_valid is True
    assert "Docker" in norm.description
    assert norm.country == "Remote"


@pytest.mark.asyncio
async def test_confs_tech_adapter_skips_past_and_normalizes_upcoming():
    adapter = ConfsTechEventsAdapter(source_config={"topics": ["python"], "year": 2027}, rate_policy=RateLimitPolicy())
    seeds = [s async for s in adapter.discover({})]
    assert seeds[0].url.endswith("/2027/python.json")

    future_start = (datetime.now(timezone.utc) + timedelta(days=60)).strftime("%Y-%m-%d")
    future_end = (datetime.now(timezone.utc) + timedelta(days=62)).strftime("%Y-%m-%d")

    artifact = _artifact(
        seeds[0].url,
        [
            {
                "name": "Past Python Conf",
                "url": "https://past.example.com",
                "startDate": "2020-01-01",
                "endDate": "2020-01-02",
                "city": "London",
                "country": "UK",
                "online": False,
            },
            {
                "name": "PyCon Africa",
                "url": "https://africa.pycon.org",
                "startDate": future_start,
                "endDate": future_end,
                "city": "Lagos",
                "country": "Nigeria",
                "online": True,
            },
        ],
        meta={"topic": "python", "year": 2027},
    )
    items, _ = await adapter.extract(artifact)
    assert len(items) == 1

    norm = adapter.normalize(items[0])
    outcome = adapter.validate(norm)
    assert outcome.is_valid is True
    assert norm.name == "PyCon Africa"
    assert norm.event_type == "CONFERENCE"
    assert norm.delivery_mode == "HYBRID"
    assert norm.city == "Lagos"
    assert norm.country == "Nigeria"
