from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from nemesis.agents.lifecycle import ACTIVE_STATES, TransitionActor, actor_may_enter, can_transition
from nemesis.audit.service import audit
from nemesis.core.errors import InvalidTransitionError, NotFoundError
from nemesis.domain.enums import AgentLifecycleState
from nemesis.domain.models import Agent, AgentStateTransition
from nemesis.events.service import EventSeverity, EventType, record_event


def get_agent(session: Session, agent_id: uuid.UUID) -> Agent:
    agent = session.scalar(select(Agent).options(selectinload(Agent.identity)).where(Agent.id == agent_id))
    if agent is None:
        raise NotFoundError("Agent not found")
    return agent


def list_agents(session: Session, *, limit: int = 100, offset: int = 0) -> list[Agent]:
    stmt = select(Agent).options(selectinload(Agent.identity)).order_by(Agent.created_at).limit(limit).offset(offset)
    return list(session.scalars(stmt))


def transition_agent(
    session: Session,
    agent: Agent,
    target: AgentLifecycleState,
    *,
    actor: TransitionActor,
    actor_user_id: uuid.UUID | None = None,
    reason: str = "",
) -> AgentStateTransition:
    current = AgentLifecycleState(agent.lifecycle_state)
    if not can_transition(current, target):
        raise InvalidTransitionError(
            f"Cannot transition agent from '{current.value}' to '{target.value}'",
            details={"from": current.value, "to": target.value},
        )
    if not actor_may_enter(actor, target):
        raise InvalidTransitionError(
            f"State '{target.value}' can only be entered by the agent runtime",
            details={"from": current.value, "to": target.value, "actor": actor.value},
            code="runtime_only_state",
        )
    agent.lifecycle_state = target.value
    record = AgentStateTransition(
        agent_id=agent.id,
        from_state=current.value,
        to_state=target.value,
        reason=reason,
        actor_type=actor.value,
        actor_user_id=actor_user_id,
    )
    session.add(record)
    session.flush()
    audit(
        session,
        action="agent.transition",
        actor_user_id=actor_user_id,
        actor_type=actor.value if actor_user_id is None else "user",
        target_type="agent",
        target_id=agent.id,
        details={"from": current.value, "to": target.value, "reason": reason},
    )
    record_event(
        session,
        EventType.AGENT_LIFECYCLE_CHANGED,
        agent_id=agent.id,
        world_id=agent.home_world_id,
        actor_user_id=actor_user_id,
        payload={"from": current.value, "to": target.value, "actor": actor.value, "reason": reason},
    )
    return record


def list_transitions(session: Session, agent_id: uuid.UUID) -> list[AgentStateTransition]:
    return list(
        session.scalars(
            select(AgentStateTransition)
            .where(AgentStateTransition.agent_id == agent_id)
            .order_by(AgentStateTransition.id.asc())
        )
    )


def emergency_stop(session: Session, *, actor_user_id: uuid.UUID, reason: str) -> list[uuid.UUID]:
    """Pause every agent in an active state."""
    active = [s.value for s in ACTIVE_STATES]
    agents = list(session.scalars(select(Agent).where(Agent.lifecycle_state.in_(active)).with_for_update()))
    for agent in agents:
        transition_agent(
            session,
            agent,
            AgentLifecycleState.PAUSED,
            actor=TransitionActor.SYSTEM,
            actor_user_id=None,
            reason=f"emergency stop: {reason}",
        )
    record_event(
        session,
        EventType.EMERGENCY_STOP,
        severity=EventSeverity.CRITICAL,
        actor_user_id=actor_user_id,
        payload={"paused_agents": len(agents), "reason": reason},
    )
    return [a.id for a in agents]
