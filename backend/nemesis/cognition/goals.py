"""Autonomous goal engine (persistence and lifecycle)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.errors import AppError, ConflictError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import GoalStatus, MemoryKind, MemoryTrust
from nemesis.domain.models import AgentGoal
from nemesis.events.service import record_event
from nemesis.memory import service as memory

MAX_OPEN_GOALS = 25
OPEN = (GoalStatus.PROPOSED.value, GoalStatus.ACTIVE.value, GoalStatus.BLOCKED.value, GoalStatus.SUSPENDED.value)

TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"active", "abandoned"},
    "active": {"blocked", "suspended", "completed", "abandoned"},
    "blocked": {"active", "suspended", "abandoned"},
    "suspended": {"active", "abandoned"},
    "completed": set(),
    "abandoned": set(),
}


def get_goal(session: Session, agent_id: uuid.UUID, goal_id: uuid.UUID) -> AgentGoal:
    goal = session.scalar(select(AgentGoal).where(AgentGoal.id == goal_id, AgentGoal.agent_id == agent_id))
    if goal is None:
        raise NotFoundError("Goal not found")
    return goal


def list_goals(session: Session, agent_id: uuid.UUID, statuses: list[str] | None = None) -> list[AgentGoal]:
    stmt = select(AgentGoal).where(AgentGoal.agent_id == agent_id)
    if statuses:
        stmt = stmt.where(AgentGoal.status.in_(statuses))
    return list(session.scalars(stmt.order_by(AgentGoal.priority.desc(), AgentGoal.created_at)))


def create_goal(
    session: Session,
    agent_id: uuid.UUID,
    *,
    title: str,
    category: str,
    description: str = "",
    priority: int = 5,
    success_criteria: str = "",
    parent_goal_id: uuid.UUID | None = None,
    source: str = "owner",
    actor_user_id: uuid.UUID | None = None,
) -> AgentGoal:
    open_count = session.scalar(
        select(func.count()).select_from(AgentGoal).where(AgentGoal.agent_id == agent_id, AgentGoal.status.in_(OPEN))
    ) or 0
    if open_count >= MAX_OPEN_GOALS:
        raise AppError(f"Agent already has {MAX_OPEN_GOALS} open goals", code="goal_limit")
    parent = get_goal(session, agent_id, parent_goal_id) if parent_goal_id else None
    # Owner goals are active immediately. Agent goals are proposals, except
    # sub-goals of an already active goal (task decomposition).
    auto_policy: str | None = None
    if source == "owner" or (parent is not None and parent.status == GoalStatus.ACTIVE.value):
        status = GoalStatus.ACTIVE.value
    else:
        # Phase 03: safe internal goals become active automatically when the
        # agent's owner-assigned autonomy policy explicitly allows the category.
        from nemesis.capabilities.policies import auto_activates_goal

        auto_policy = auto_activates_goal(session, agent_id, category) if source == "agent" else None
        status = GoalStatus.ACTIVE.value if auto_policy else GoalStatus.PROPOSED.value
    if session.scalar(select(AgentGoal.id).where(AgentGoal.agent_id == agent_id, AgentGoal.status.in_(OPEN),
                                                 func.lower(AgentGoal.title) == title.strip().lower())):
        raise ConflictError("An open goal with this title already exists")
    goal = AgentGoal(agent_id=agent_id, title=title.strip(), category=category, description=description,
                     priority=priority, success_criteria=success_criteria, parent_goal_id=parent_goal_id,
                     source=source, status=status)
    session.add(goal)
    session.flush()
    memory.remember(session, agent_id, kind=MemoryKind.GOAL,
                    content=f"Goal ({status}, source: {source}): {goal.title}. {description}"[:1000],
                    source=f"goal:{goal.id}", importance=0.7, confidence=1.0,
                    trust=MemoryTrust.OWNER_PROVIDED if source == "owner" else MemoryTrust.SYSTEM_OBSERVED)
    audit(session, action="goal.create", actor_user_id=actor_user_id, actor_type="user" if actor_user_id else "agent",
          target_type="agent_goal", target_id=goal.id, details={"agent_id": str(agent_id), "source": source, "status": status,
                   "auto_activated_by_policy": auto_policy})
    record_event(session, "agent.goal_created", agent_id=agent_id, actor_user_id=actor_user_id,
                 payload={"goal_id": str(goal.id), "title": goal.title, "status": status, "source": source})
    return goal


def set_status(
    session: Session, goal: AgentGoal, status: str, *, reason: str = "", actor_user_id: uuid.UUID | None = None
) -> AgentGoal:
    if status == goal.status:
        return goal
    if status not in TRANSITIONS[goal.status]:
        raise AppError(f"Cannot change goal from '{goal.status}' to '{status}'", code="invalid_goal_transition")
    old = goal.status
    goal.status = status
    goal.status_reason = reason[:500]
    if status == GoalStatus.COMPLETED.value:
        goal.completed_at = utcnow()
        goal.progress = 100
        memory.remember(session, goal.agent_id, kind=MemoryKind.GOAL, content=f"Completed goal: {goal.title}",
                        source=f"goal:{goal.id}", importance=0.8, confidence=0.8, trust=MemoryTrust.SYSTEM_OBSERVED)
    audit(session, action="goal.status", actor_user_id=actor_user_id, actor_type="user" if actor_user_id else "agent",
          target_type="agent_goal", target_id=goal.id, details={"from": old, "to": status, "reason": reason[:200]})
    record_event(session, "agent.goal_status_changed", agent_id=goal.agent_id, actor_user_id=actor_user_id,
                 payload={"goal_id": str(goal.id), "from": old, "to": status})
    return goal


def update_goal(session: Session, goal: AgentGoal, changes: dict[str, Any], *, actor_user_id: uuid.UUID) -> AgentGoal:
    status = changes.pop("status", None)
    reason = changes.pop("status_reason", "")
    for k, v in changes.items():
        setattr(goal, k, v.value if hasattr(v, "value") else v)
    if status:
        set_status(session, goal, status.value if hasattr(status, "value") else status, reason=reason, actor_user_id=actor_user_id)
    return goal


def serialize(g: AgentGoal) -> dict[str, Any]:
    return {
        "id": str(g.id), "title": g.title, "description": g.description, "category": g.category,
        "priority": g.priority, "status": g.status, "source": g.source, "progress": g.progress,
        "success_criteria": g.success_criteria, "parent_goal_id": str(g.parent_goal_id) if g.parent_goal_id else None,
        "latest_plan": g.latest_plan, "status_reason": g.status_reason,
        "created_at": g.created_at.isoformat() if g.created_at else None,
        "completed_at": g.completed_at.isoformat() if g.completed_at else None,
    }
