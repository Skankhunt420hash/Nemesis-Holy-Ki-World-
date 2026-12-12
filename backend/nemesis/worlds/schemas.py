"""Validated world/dimension/portal schemas.

``WorldConfig`` is the *basic* parameter set for Phase 01. These values are
stored and versioned; no simulation consumes them yet (Phases 9, 13, 16).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nemesis.domain.enums import PortalStatus, WorldStatus

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
DESIGNATION_PATTERN = r"^[A-Z0-9][A-Z0-9-]{0,39}$"


class Climate(StrEnum):
    TEMPERATE = "temperate"
    ARID = "arid"
    TROPICAL = "tropical"
    ARCTIC = "arctic"
    VOLCANIC = "volcanic"
    CUSTOM = "custom"


class Terrain(StrEnum):
    CONTINENTAL = "continental"
    ARCHIPELAGO = "archipelago"
    OCEANIC = "oceanic"
    DESERT = "desert"
    MOUNTAINOUS = "mountainous"
    FLAT = "flat"
    CUSTOM = "custom"


class Atmosphere(StrEnum):
    BREATHABLE = "breathable"
    THIN = "thin"
    TOXIC = "toxic"
    NONE = "none"


class WorldConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int = Field(default=0, ge=0, le=2**63 - 1, description="Procedural generation seed")
    gravity: float = Field(default=9.81, ge=0, le=500, description="m/s^2 within the simulation")
    day_length_hours: float = Field(default=24.0, gt=0, le=10_000)
    time_scale: float = Field(default=1.0, ge=0, le=10_000, description="Simulation time multiplier")
    climate: Climate = Climate.TEMPERATE
    terrain: Terrain = Terrain.CONTINENTAL
    atmosphere: Atmosphere = Atmosphere.BREATHABLE
    technology_level: int = Field(default=0, ge=0, le=100)
    max_population: int = Field(default=1000, ge=0, le=10_000_000)


class WorldConfigPatch(BaseModel):
    """Partial update; unspecified fields keep their current value."""

    model_config = ConfigDict(extra="forbid")

    seed: int | None = Field(default=None, ge=0, le=2**63 - 1)
    gravity: float | None = Field(default=None, ge=0, le=500)
    day_length_hours: float | None = Field(default=None, gt=0, le=10_000)
    time_scale: float | None = Field(default=None, ge=0, le=10_000)
    climate: Climate | None = None
    terrain: Terrain | None = None
    atmosphere: Atmosphere | None = None
    technology_level: int | None = Field(default=None, ge=0, le=100)
    max_population: int | None = Field(default=None, ge=0, le=10_000_000)


class Coordinates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: float = Field(default=0.0, allow_inf_nan=False)
    y: float = Field(default=0.0, allow_inf_nan=False)
    z: float = Field(default=0.0, allow_inf_nan=False)
    w: float = Field(default=0.0, allow_inf_nan=False)


class DimensionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    designation: str | None = Field(default=None, pattern=DESIGNATION_PATTERN)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    coordinates: Coordinates = Field(default_factory=Coordinates)


class WorldCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, min_length=1, max_length=80, pattern=SLUG_PATTERN)
    description: str = Field(default="", max_length=5000)
    status: WorldStatus = WorldStatus.DRAFT
    config: WorldConfig = Field(default_factory=WorldConfig)
    primary_dimension: DimensionCreate = Field(default_factory=DimensionCreate)

    @model_validator(mode="after")
    def _strip(self) -> WorldCreate:
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("name must not be blank")
        return self


class WorldUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=5000)
    status: WorldStatus | None = None
    config: WorldConfigPatch | None = None
    expected_version: int | None = Field(default=None, ge=1, description="Optimistic concurrency check")


class DimensionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    designation: str
    name: str
    is_primary: bool
    coordinates: dict
    created_at: datetime


class WorldOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    slug: str
    name: str
    description: str
    status: WorldStatus
    config: WorldConfig
    is_dev_fixture: bool
    version: int
    owner_user_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    dimensions: list[DimensionOut]


class WorldSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    slug: str
    name: str
    status: WorldStatus
    is_dev_fixture: bool
    version: int
    created_at: datetime
    updated_at: datetime


class PortalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_world_id: uuid.UUID
    target_world_id: uuid.UUID
    name: str | None = Field(default=None, min_length=1, max_length=120)
    bidirectional: bool = True

    @model_validator(mode="after")
    def _distinct(self) -> PortalCreate:
        if self.source_world_id == self.target_world_id:
            raise ValueError("A portal must connect two different worlds")
        return self


class PortalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    source_world_id: uuid.UUID
    target_world_id: uuid.UUID
    name: str
    bidirectional: bool
    status: PortalStatus
    created_by_user_id: uuid.UUID | None
    created_at: datetime
