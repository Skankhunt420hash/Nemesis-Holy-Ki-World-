"""Performance Control Engine.

Each mode is a set of *limits and scheduling parameters* — not a claim about
model speed. ULTRA SPEED raises scheduling priority and shortens the interval;
it does not make the model faster. All values are clamped by global caps.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nemesis.core.config import get_settings
from nemesis.core.errors import AppError
from nemesis.domain.enums import PerformanceMode


class ModeProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_model_calls: int = Field(ge=1, le=100)
    max_operations: int = Field(ge=0, le=50)
    max_runtime_seconds: int = Field(ge=10, le=86_400)
    max_retries: int = Field(ge=0, le=5)
    max_output_tokens: int = Field(ge=64, le=8192)
    memory_retrieval_limit: int = Field(ge=0, le=50)
    interval_seconds: int = Field(ge=30, le=7 * 86_400)
    priority: int = Field(ge=0, le=100)
    temperature: float = Field(ge=0.0, le=1.5)
    plan_review: bool = False  # extra validation pass (DEEP THINKING)
    evolution_focus: bool = False  # capability gaps & improvement proposals (EVOLUTION)


PROFILES: dict[PerformanceMode, ModeProfile] = {
    PerformanceMode.ECO: ModeProfile(max_model_calls=3, max_operations=2, max_runtime_seconds=240, max_retries=1,
                                     max_output_tokens=600, memory_retrieval_limit=5, interval_seconds=3600,
                                     priority=1, temperature=0.3),
    PerformanceMode.NORMAL: ModeProfile(max_model_calls=4, max_operations=3, max_runtime_seconds=360, max_retries=1,
                                        max_output_tokens=800, memory_retrieval_limit=8, interval_seconds=900,
                                        priority=5, temperature=0.3),
    PerformanceMode.ULTRA_SPEED: ModeProfile(max_model_calls=4, max_operations=3, max_runtime_seconds=360,
                                             max_retries=1, max_output_tokens=600, memory_retrieval_limit=6,
                                             interval_seconds=300, priority=10, temperature=0.3),
    PerformanceMode.DEEP_THINKING: ModeProfile(max_model_calls=6, max_operations=4, max_runtime_seconds=900,
                                               max_retries=2, max_output_tokens=1200, memory_retrieval_limit=12,
                                               interval_seconds=1800, priority=4, temperature=0.2, plan_review=True),
    PerformanceMode.EVOLUTION: ModeProfile(max_model_calls=5, max_operations=4, max_runtime_seconds=600,
                                           max_retries=1, max_output_tokens=1000, memory_retrieval_limit=10,
                                           interval_seconds=1800, priority=3, temperature=0.4, evolution_focus=True),
}


def resolve(mode: str, custom: dict[str, Any] | None = None) -> ModeProfile:
    """Effective limits for a mode, clamped to the global caps."""
    pm = PerformanceMode(mode)
    if pm is PerformanceMode.CUSTOM:
        base = PROFILES[PerformanceMode.NORMAL].model_dump()
        base.update(custom or {})
        try:
            profile = ModeProfile.model_validate(base)
        except ValidationError as exc:
            raise AppError("Invalid custom performance limits", code="invalid_custom_limits",
                           details=[{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]) from exc
    else:
        profile = PROFILES[pm].model_copy()
    s = get_settings()
    profile.max_model_calls = min(profile.max_model_calls, s.cycle_max_model_calls)
    profile.max_runtime_seconds = min(profile.max_runtime_seconds, s.cycle_max_runtime_seconds)
    profile.max_operations = min(profile.max_operations, s.cycle_max_operations)
    return profile


def describe_all() -> dict[str, Any]:
    return {m.value: resolve(m.value).model_dump() for m in PerformanceMode if m is not PerformanceMode.CUSTOM} | {
        "custom": {"configurable": sorted(ModeProfile.model_fields), "base": "normal"}
    }
