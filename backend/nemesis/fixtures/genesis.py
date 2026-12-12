"""DEVELOPMENT FIXTURE: GENESIS C-63.

Optional sample world for local development. It is flagged with
``is_dev_fixture = True`` and labelled as such everywhere it is displayed.
It contains configuration only — no agents, civilizations or activity.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.domain.models import World
from nemesis.worlds.schemas import Coordinates, DimensionCreate, WorldConfig, WorldCreate
from nemesis.worlds.service import create_world

GENESIS_SLUG = "genesis-c-63"


def ensure_genesis_c63(session: Session) -> tuple[World, bool]:
    """Create the fixture if missing. Returns (world, created)."""
    existing = session.scalar(select(World).where(World.slug == GENESIS_SLUG))
    if existing is not None:
        return existing, False
    data = WorldCreate(
        name="GENESIS C-63",
        slug=GENESIS_SLUG,
        description="[DEVELOPMENT FIXTURE] Sample world record for local development and testing.",
        config=WorldConfig(seed=63, climate="temperate", terrain="continental", technology_level=1),
        primary_dimension=DimensionCreate(
            designation="C-63", name="Genesis C-63 Prime", coordinates=Coordinates(x=0, y=0, z=63, w=0)
        ),
    )
    world = create_world(session, data, actor_user_id=None, is_dev_fixture=True)
    return world, True
