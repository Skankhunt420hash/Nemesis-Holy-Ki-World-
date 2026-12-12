from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from nemesis.domain.enums import AgentLifecycleState, GoalCategory, MemoryKind, PerformanceMode
from nemesis.genesis.dna import DigitalDNA

SPECIES_PRESETS = {
    "human": "Human",
    "robot": "Robot",
    "alien": "Alien",
    "chicken": "Intelligent chicken",
    "cow": "Intelligent cow",
    "fox": "Intelligent fox",
    "owl": "Intelligent owl",
    "cat": "Intelligent cat",
    "custom": "Custom species",
}
SPECIES_PATTERN = r"^[a-z0-9_-]{1,64}$"


class IdentityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    personality: dict[str, Any] = Field(default_factory=dict)
    appearance: dict[str, Any] = Field(default_factory=dict)
    biography: str = Field(default="", max_length=10_000)
    communication_style: str = Field(default="", max_length=200)
    interests: list[str] = Field(default_factory=list, max_length=20)
    motivations: list[str] = Field(default_factory=list, max_length=20)


class InitialGoal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=2000)
    category: GoalCategory
    priority: int = Field(default=5, ge=1, le=10)
    success_criteria: str = Field(default="", max_length=2000)


class MemoryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retrieval_limit: int | None = Field(default=None, ge=0, le=50)
    min_importance: float = Field(default=0.0, ge=0.0, le=1.0)
    store_conversations: bool = True


class BudgetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    daily_model_calls: int = Field(ge=0, le=100_000)
    daily_tokens: int = Field(ge=0, le=100_000_000)
    daily_capability_calls: int = Field(ge=0, le=100_000)


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: float = Field(default=0.0, allow_inf_nan=False)
    y: float = Field(default=0.0, allow_inf_nan=False)
    z: float = Field(default=0.0, allow_inf_nan=False)
    heading: float = Field(default=0.0, allow_inf_nan=False)


class AgentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    species: str = Field(default="human", pattern=SPECIES_PATTERN)
    is_intelligent: bool = True
    home_world_id: uuid.UUID | None = None
    dimension_id: uuid.UUID | None = None
    identity: IdentityIn = Field(default_factory=IdentityIn)
    specialization: str = Field(default="generalist", min_length=1, max_length=120)
    potential_specializations: list[str] = Field(default_factory=list, max_length=20)
    dna: DigitalDNA | None = None
    goals: list[InitialGoal] = Field(default_factory=list, max_length=5)
    provider_id: uuid.UUID | None = None
    model_name: str | None = Field(default=None, max_length=200)
    performance_mode: PerformanceMode = PerformanceMode.ECO
    custom_limits: dict[str, Any] = Field(default_factory=dict)
    memory_config: MemoryConfig = Field(default_factory=MemoryConfig)
    budget: BudgetConfig | None = None
    position: Position = Field(default_factory=Position)


class AgentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    identity: IdentityIn | None = None
    specialization: str | None = Field(default=None, min_length=1, max_length=120)
    potential_specializations: list[str] | None = Field(default=None, max_length=20)
    provider_id: uuid.UUID | None = None
    clear_provider: bool = False
    model_name: str | None = Field(default=None, max_length=200)
    performance_mode: PerformanceMode | None = None
    custom_limits: dict[str, Any] | None = None
    memory_config: MemoryConfig | None = None
    autonomy_interval_seconds: int | None = Field(default=None, ge=30, le=7 * 86_400)
    position: Position | None = None


class CloneRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    include_dna: bool = True
    include_appearance: bool = True
    include_personality: bool = True
    include_goals: bool = False
    include_capabilities: bool = True
    memory_kinds: list[MemoryKind] = Field(default_factory=list, max_length=6)


class LocationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world_id: uuid.UUID
    dimension_id: uuid.UUID | None = None
    reason: str = Field(default="", max_length=500)


class IdentityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    display_name: str
    personality: dict[str, Any]
    appearance: dict[str, Any]
    biography: str
    communication_style: str = ""
    interests: list[Any] = []
    motivations: list[Any] = []


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    name_generated: bool = False
    species: str
    is_intelligent: bool
    lifecycle_state: AgentLifecycleState
    schedule_status: str
    home_world_id: uuid.UUID | None
    dimension_id: uuid.UUID | None = None
    civilization_id: uuid.UUID | None = None
    workspace_ref: str | None = None
    specialization: str
    potential_specializations: list[Any]
    provider_id: uuid.UUID | None
    model_name: str | None
    performance_mode: PerformanceMode
    custom_limits: dict[str, Any]
    memory_config: dict[str, Any]
    autonomy_enabled: bool
    autonomy_interval_seconds: int | None
    next_run_at: datetime | None
    parent_agent_id: uuid.UUID | None
    generation: int
    position: dict[str, Any]
    cycles_completed: int
    cycles_failed: int
    created_at: datetime
    updated_at: datetime
    digital_age_seconds: int = 0
    identity: IdentityOut | None
