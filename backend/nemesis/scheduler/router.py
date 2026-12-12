"""Autonomous Agent Scheduler controls."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nemesis.core.config import get_settings
from nemesis.core.database import get_db
from nemesis.domain.models import Agent, SchedulerJob
from nemesis.resources import budget
from nemesis.scheduler import queue
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission

router = APIRouter(prefix="/scheduler", tags=["scheduler"])


class SchedulerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    autonomy_enabled: bool | None = None
    max_concurrent: int | None = Field(default=None, ge=1, le=64)


def _status(db: Session) -> dict[str, Any]:
    counts = dict(db.execute(select(SchedulerJob.status, func.count()).group_by(SchedulerJob.status)).all())
    g = budget.global_budget(db)
    return {
        "settings": queue.scheduler_settings(db),
        "limits": {"global_max_concurrent_cycles": get_settings().global_max_concurrent_cycles,
                   "tick_seconds": get_settings().scheduler_tick_seconds,
                   "job_lease_seconds": get_settings().job_lease_seconds},
        "jobs": {k: int(v) for k, v in counts.items()},
        "autonomous_agents": db.scalar(select(func.count()).select_from(Agent).where(Agent.autonomy_enabled.is_(True))) or 0,
        "global_budget": {"max_model_calls": g.max_model_calls, "used_model_calls": g.used_model_calls,
                          "max_tokens": g.max_llm_tokens, "used_tokens": g.used_llm_tokens,
                          "period_started_at": g.period_started_at.isoformat()},
        "worker_note": "Cycles execute only while a scheduler worker process is running (python -m nemesis.worker).",
    }


@router.get("")
def scheduler_status(_: Principal = Depends(require(Permission.AGENTS_READ)), db: Session = Depends(get_db)) -> dict[str, Any]:
    result = _status(db)
    db.commit()  # global budget row may have been created/rolled
    return result


@router.patch("")
def update_scheduler(body: SchedulerUpdate, principal: Principal = Depends(require(Permission.SCHEDULER_CONTROL)),
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    queue.update_scheduler_settings(db, body.model_dump(exclude_none=True), actor_user_id=principal.user.id)
    db.commit()
    return _status(db)
