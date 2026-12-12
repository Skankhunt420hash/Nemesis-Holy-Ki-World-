from __future__ import annotations

import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

from nemesis.domain.enums import AgentLifecycleState


class TransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to_state: AgentLifecycleState
    reason: str = Field(default="", max_length=500)


class TransitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    from_state: AgentLifecycleState | None
    to_state: AgentLifecycleState
    reason: str
    actor_type: str
    actor_user_id: uuid.UUID | None
    created_at: datetime
