"""Let the OpenStreetMap source check several businesses' websites at once.

Revision ID: 012_osm_item_concurrency
Revises: 011_google_places_guardrails
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "012_osm_item_concurrency"
down_revision: Union[str, None] = "011_google_places_guardrails"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text(
        "UPDATE sources SET adapter_config = COALESCE(adapter_config, '{}'::jsonb) || '{\"item_concurrency\": 6}'::jsonb "
        "WHERE slug = 'osm_overpass_businesses' AND NOT (COALESCE(adapter_config, '{}'::jsonb) ? 'item_concurrency')"
    ))


def downgrade() -> None:
    op.execute(sa.text(
        "UPDATE sources SET adapter_config = adapter_config - 'item_concurrency' WHERE slug = 'osm_overpass_businesses'"
    ))
