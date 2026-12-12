from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from nemesis.domain.enums import AgentLifecycleState


class IdentityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    personality: dict[str, Any] = Field(default_factory=dict)
    appearance: dict[str, Any] = Field(default_factory=dict)
    biography: str = Field(default="", max_length=10_000)


class AgentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    species: str = Field(default="humanoid", min_length=1, max_length=64, pattern=r"^[a-z0-9_-]+$")
    home_world_id: uuid.UUID | None = None
    identity: IdentityIn = Field(default_factory=IdentityIn)


class TransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to_state: AgentLifecycleState
    reason: str = Field(default="", max_length=500)


class IdentityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    display_name: str
    personality: dict[str, Any]
    appearance: dict[str, Any]
    biography: str


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    species: str
    is_intelligent: bool
    lifecycle_state: AgentLifecycleState
    home_world_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    identity: IdentityOut | None


class TransitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    from_state: AgentLifecycleState | None
    to_state: AgentLifecycleState
    reason: str
    actor_type: str
    actor_user_id: uuid.UUID | None
    created_at: datetime
