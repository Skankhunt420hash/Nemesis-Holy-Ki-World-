"""Genesis Engine: agent creation, editing, cloning, location and life support."""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from nemesis.agents.lifecycle import TransitionActor
from nemesis.agents.service import transition_agent
from nemesis.audit.service import audit
from nemesis.brain.errors import NoProviderError
from nemesis.brain.service import resolve_brain
from nemesis.capabilities import runtime as caps
from nemesis.cognition import goals as goal_service
from nemesis.cognition.modes import resolve as resolve_mode
from nemesis.core.config import get_settings
from nemesis.core.errors import AppError, ConflictError, LimitExceededError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import (
    AgentLifecycleState as S,
)
from nemesis.domain.enums import (
    GoalStatus,
    JobSource,
    MemoryKind,
    MemoryTrust,
    PerformanceMode,
    ScheduleStatus,
    WorldStatus,
)
from nemesis.domain.models import (
    AIProvider,
    Agent,
    AgentGoal,
    AgentIdentity,
    AgentMemory,
    AgentMigration,
    AgentStateTransition,
    Dimension,
    World,
)
from nemesis.events.service import record_event
from nemesis.genesis import dna as dna_service
from nemesis.genesis.schemas import AgentCreate, AgentUpdate, CloneRequest, LocationUpdate
from nemesis.memory import service as memory
from nemesis.resources import budget
from nemesis.scheduler import queue

_SYLLABLES = ["or", "ion", "vex", "ka", "ly", "ra", "zen", "tor", "mi", "sa", "nyx", "el", "dar", "qu", "is", "va"]


def generate_name() -> str:
    core = "".join(secrets.choice(_SYLLABLES) for _ in range(2)).upper()
    return f"{core} {secrets.choice('ABCDEFGHKMNPRSTVXZ')}-{secrets.randbelow(900) + 100}"


def _population(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Agent).where(Agent.lifecycle_state != S.ARCHIVED.value)) or 0


def _check_population(session: Session, extra: int = 1) -> None:
    if _population(session) + extra > get_settings().max_agents:
        raise LimitExceededError("Configured agent population limit reached")


def _resolve_location(session: Session, world_id: uuid.UUID | None, dimension_id: uuid.UUID | None) -> tuple[World | None, Dimension | None]:
    if world_id is None and dimension_id is None:
        return None, None
    if dimension_id is not None:
        dim = session.get(Dimension, dimension_id)
        if dim is None:
            raise NotFoundError("Dimension not found")
        if world_id is not None and dim.world_id != world_id:
            raise AppError("Dimension does not belong to the given world", code="invalid_location")
        world = session.get(World, dim.world_id)
    else:
        world = session.get(World, world_id)
        if world is None:
            raise NotFoundError("World not found")
        dim = next((d for d in world.dimensions if d.is_primary), world.dimensions[0] if world.dimensions else None)
    assert world is not None
    if world.status == WorldStatus.ARCHIVED.value:
        raise AppError("Cannot assign agents to an archived world", code="world_archived")
    return world, dim


def _check_provider(session: Session, provider_id: uuid.UUID | None) -> None:
    if provider_id is not None and session.get(AIProvider, provider_id) is None:
        raise NotFoundError("AI provider not found")


def create_agent(session: Session, data: AgentCreate, *, actor_user_id: uuid.UUID) -> Agent:
    _check_population(session)
    if not data.is_intelligent and (data.provider_id or data.goals or data.dna):
        raise AppError("Ordinary simulated creatures have no AI runtime, goals or DNA", code="not_intelligent")
    world, dim = _resolve_location(session, data.home_world_id, data.dimension_id)
    _check_provider(session, data.provider_id)
    if data.performance_mode is PerformanceMode.CUSTOM:
        resolve_mode("custom", data.custom_limits)  # validate
    name = (data.name or "").strip() or generate_name()
    agent = Agent(
        name=name, name_generated=not (data.name or "").strip(), species=data.species,
        is_intelligent=data.is_intelligent, lifecycle_state=S.CREATED.value, created_by_user_id=actor_user_id,
        home_world_id=world.id if world else None, dimension_id=dim.id if dim else None,
        specialization=data.specialization, potential_specializations=data.potential_specializations,
        provider_id=data.provider_id, model_name=data.model_name, performance_mode=data.performance_mode.value,
        custom_limits=data.custom_limits, memory_config=data.memory_config.model_dump(),
        position=data.position.model_dump(), schedule_status=ScheduleStatus.INACTIVE.value,
    )
    ident = data.identity
    agent.identity = AgentIdentity(
        display_name=ident.display_name or name, personality=ident.personality, appearance=ident.appearance,
        biography=ident.biography, communication_style=ident.communication_style, interests=ident.interests,
        motivations=ident.motivations,
    )
    session.add(agent)
    session.flush()
    agent.workspace_ref = f"workspace/{agent.id}"  # logical only: no file-system access in Phase 02
    session.add(AgentStateTransition(agent_id=agent.id, from_state=None, to_state=S.CREATED.value, reason="genesis",
                                     actor_type=TransitionActor.USER.value, actor_user_id=actor_user_id))
    b = budget.create_agent_budget(session, agent.id)
    if data.budget:
        b.max_model_calls, b.max_llm_tokens, b.max_tool_calls = (
            data.budget.daily_model_calls, data.budget.daily_tokens, data.budget.daily_capability_calls)
    if agent.is_intelligent:
        dna_service.write_dna(session, agent.id, data.dna or dna_service.DigitalDNA(), source="genesis",
                              note="genesis", actor_user_id=actor_user_id)
        for cap_id in caps.DEFAULT_GRANTS:
            caps.grant(session, agent.id, cap_id, actor_user_id=None)
        for g in data.goals:
            goal_service.create_goal(session, agent.id, title=g.title, description=g.description, category=g.category.value,
                                     priority=g.priority, success_criteria=g.success_criteria, source="owner",
                                     actor_user_id=actor_user_id)
        memory.remember(session, agent.id, kind=MemoryKind.EPISODIC,
                        content=f"I was created as {name}, a {data.species} agent specialised in {data.specialization}.",
                        source="genesis", importance=0.6, confidence=1.0, trust=MemoryTrust.SYSTEM_OBSERVED)
    audit(session, action="agent.create", actor_user_id=actor_user_id, target_type="agent", target_id=agent.id,
          details={"species": agent.species, "intelligent": agent.is_intelligent, "generated_name": agent.name_generated})
    record_event(session, "agent.created", agent_id=agent.id, world_id=agent.home_world_id, actor_user_id=actor_user_id,
                 payload={"name": agent.name, "species": agent.species, "intelligent": agent.is_intelligent})
    return agent


def update_agent(session: Session, agent: Agent, data: AgentUpdate, *, actor_user_id: uuid.UUID) -> Agent:
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return agent
    if "provider_id" in changes and data.provider_id is not None:
        if not agent.is_intelligent:
            raise AppError("Simulated creatures cannot be given an AI provider", code="not_intelligent")
        _check_provider(session, data.provider_id)
        agent.provider_id = data.provider_id
    if data.clear_provider:
        agent.provider_id = None
        agent.model_name = None
    if data.name is not None:
        agent.name, agent.name_generated = data.name.strip(), False
    if data.identity is not None and agent.identity is not None:
        for key, value in data.identity.model_dump(exclude_unset=True).items():
            setattr(agent.identity, key, value)
    for key in ("specialization", "potential_specializations", "model_name", "custom_limits", "autonomy_interval_seconds"):
        if key in changes and changes[key] is not None:
            setattr(agent, key, changes[key])
    if data.performance_mode is not None:
        agent.performance_mode = data.performance_mode.value
    if data.memory_config is not None:
        agent.memory_config = data.memory_config.model_dump()
    if data.position is not None:
        agent.position = data.position.model_dump()
    resolve_mode(agent.performance_mode, agent.custom_limits)  # validate combined settings
    audit(session, action="agent.update", actor_user_id=actor_user_id, target_type="agent", target_id=agent.id,
          details={"fields": sorted(k for k in changes if k != "clear_provider")})
    record_event(session, "agent.updated", agent_id=agent.id, actor_user_id=actor_user_id,
                 payload={"fields": sorted(changes)})
    return agent


def set_budget(session: Session, agent: Agent, cfg: dict[str, int], *, actor_user_id: uuid.UUID) -> dict[str, Any]:
    b = budget.agent_budget(session, agent.id, lock=True)
    b.max_model_calls = cfg["daily_model_calls"]
    b.max_llm_tokens = cfg["daily_tokens"]
    b.max_tool_calls = cfg["daily_capability_calls"]
    audit(session, action="agent.budget", actor_user_id=actor_user_id, target_type="agent", target_id=agent.id, details=cfg)
    return budget_view(session, agent.id)


def budget_view(session: Session, agent_id: uuid.UUID) -> dict[str, Any]:
    b = budget.agent_budget(session, agent_id)
    return {
        "max_model_calls": b.max_model_calls, "used_model_calls": b.used_model_calls,
        "max_tokens": b.max_llm_tokens, "used_tokens": b.used_llm_tokens,
        "max_capability_calls": b.max_tool_calls, "used_capability_calls": b.used_tool_calls,
        "used_runtime_seconds": b.used_runtime_seconds, "period_seconds": b.period_seconds,
        "period_started_at": b.period_started_at.isoformat(), "paid_services_allowed": b.paid_services_allowed,
    }


# --------------------------------------------------------------------------- clone


def clone_agent(session: Session, parent: Agent, req: CloneRequest, *, actor_user_id: uuid.UUID) -> Agent:
    s = get_settings()
    if not parent.is_intelligent:
        raise AppError("Only intelligent agents can be cloned", code="not_intelligent")
    if parent.generation + 1 > s.max_clone_generation:
        raise LimitExceededError("Maximum clone generation reached")
    clones = session.scalar(select(func.count()).select_from(Agent).where(Agent.parent_agent_id == parent.id)) or 0
    if clones >= s.max_clones_per_agent:
        raise LimitExceededError("Maximum number of clones for this agent reached")
    _check_population(session)
    pid = parent.identity
    name = (req.name or "").strip() or f"{parent.name} Clone {clones + 1}"
    clone = Agent(
        name=name[:120], species=parent.species, is_intelligent=True, lifecycle_state=S.CREATED.value,
        created_by_user_id=actor_user_id, home_world_id=parent.home_world_id, dimension_id=parent.dimension_id,
        specialization=parent.specialization, potential_specializations=list(parent.potential_specializations),
        # Provider *reference* only. No secrets are stored on agents or providers.
        provider_id=parent.provider_id, model_name=parent.model_name, performance_mode=parent.performance_mode,
        custom_limits=dict(parent.custom_limits), memory_config=dict(parent.memory_config),
        position=dict(parent.position), parent_agent_id=parent.id, generation=parent.generation + 1,
        autonomy_enabled=False, schedule_status=ScheduleStatus.INACTIVE.value,
    )
    clone.identity = AgentIdentity(
        display_name=name[:120],
        personality=dict(pid.personality) if (pid and req.include_personality) else {},
        appearance=dict(pid.appearance) if (pid and req.include_appearance) else {},
        biography=f"Clone of {parent.name} (generation {parent.generation + 1}).",
        communication_style=pid.communication_style if (pid and req.include_personality) else "",
        interests=list(pid.interests) if (pid and req.include_personality) else [],
        motivations=list(pid.motivations) if (pid and req.include_personality) else [],
    )
    session.add(clone)
    session.flush()
    clone.workspace_ref = f"workspace/{clone.id}"
    session.add(AgentStateTransition(agent_id=clone.id, from_state=None, to_state=S.CREATED.value,
                                     reason=f"cloned from {parent.id}", actor_type=TransitionActor.USER.value,
                                     actor_user_id=actor_user_id))
    budget.create_agent_budget(session, clone.id)  # independent, fresh budget
    parent_dna = dna_service.current_dna(session, parent.id)
    dna = dna_service.DigitalDNA.model_validate(parent_dna.traits) if (req.include_dna and parent_dna) else dna_service.DigitalDNA()
    dna_service.write_dna(session, clone.id, dna, source="clone", note=f"cloned from {parent.id}", actor_user_id=actor_user_id)

    copied_caps: list[str] = []
    if req.include_capabilities:
        for cap_id in caps.granted_ids(session, parent.id):
            defn = caps.REGISTRY.get(cap_id)
            if defn and defn.trust_status == "internal_trusted":  # only approved, safe capabilities
                caps.grant(session, clone.id, cap_id, actor_user_id=actor_user_id)
                copied_caps.append(cap_id)

    copied_goals = 0
    if req.include_goals:
        for g in goal_service.list_goals(session, parent.id, [GoalStatus.ACTIVE.value, GoalStatus.PROPOSED.value]):
            if g.parent_goal_id is None:
                session.add(AgentGoal(agent_id=clone.id, title=g.title, description=g.description, category=g.category,
                                      priority=g.priority, status=g.status, source="clone",
                                      success_criteria=g.success_criteria))
                copied_goals += 1

    copied_memories = 0
    kinds = [k.value for k in req.memory_kinds]
    if kinds:
        rows = session.scalars(select(AgentMemory).where(AgentMemory.agent_id == parent.id, AgentMemory.kind.in_(kinds),
                                                         AgentMemory.confidential.is_(False)))
        for m in rows:
            session.add(AgentMemory(agent_id=clone.id, kind=m.kind, content=m.content, source=f"inherited:{m.id}",
                                    importance=m.importance, confidence=m.confidence, trust=m.trust,
                                    content_hash=m.content_hash, meta={**m.meta, "inherited_from_agent": str(parent.id)}))
            copied_memories += 1
    memory.remember(session, clone.id, kind=MemoryKind.EPISODIC,
                    content=f"I was cloned from {parent.name} as generation {clone.generation}.", source="genesis:clone",
                    importance=0.6, confidence=1.0, trust=MemoryTrust.SYSTEM_OBSERVED)
    details = {"parent_id": str(parent.id), "memories": copied_memories, "memory_kinds": kinds,
               "goals": copied_goals, "capabilities": copied_caps, "dna": req.include_dna}
    audit(session, action="agent.clone", actor_user_id=actor_user_id, target_type="agent", target_id=clone.id, details=details)
    record_event(session, "agent.cloned", agent_id=clone.id, actor_user_id=actor_user_id, payload=details)
    return clone


def clone_history(session: Session, agent: Agent) -> dict[str, Any]:
    ancestors = []
    cursor = agent
    while cursor.parent_agent_id is not None and len(ancestors) < 50:
        parent = session.get(Agent, cursor.parent_agent_id)
        if parent is None:
            break
        ancestors.append({"id": str(parent.id), "name": parent.name, "generation": parent.generation})
        cursor = parent
    children = session.scalars(select(Agent).where(Agent.parent_agent_id == agent.id).order_by(Agent.created_at))
    return {"ancestors": ancestors,
            "children": [{"id": str(c.id), "name": c.name, "generation": c.generation,
                          "created_at": c.created_at.isoformat()} for c in children]}


# --------------------------------------------------------------------------- location


def assign_location(session: Session, agent: Agent, data: LocationUpdate, *, actor_user_id: uuid.UUID) -> AgentMigration:
    world, dim = _resolve_location(session, data.world_id, data.dimension_id)
    assert world is not None and dim is not None
    if agent.home_world_id == world.id and agent.dimension_id == dim.id:
        raise AppError("Agent is already in this dimension", code="no_change")
    migration = AgentMigration(agent_id=agent.id, from_world_id=agent.home_world_id, from_dimension_id=agent.dimension_id,
                               to_world_id=world.id, to_dimension_id=dim.id, reason=data.reason,
                               actor_user_id=actor_user_id)
    session.add(migration)
    agent.home_world_id, agent.dimension_id = world.id, dim.id
    session.flush()
    if agent.is_intelligent:
        memory.remember(session, agent.id, kind=MemoryKind.EPISODIC,
                        content=f"I moved to world {world.name}, dimension {dim.designation}.",
                        source=f"migration:{migration.id}", importance=0.5, confidence=1.0,
                        trust=MemoryTrust.SYSTEM_OBSERVED)
    payload = {"from_world_id": str(migration.from_world_id) if migration.from_world_id else None,
               "from_dimension_id": str(migration.from_dimension_id) if migration.from_dimension_id else None,
               "to_world_id": str(world.id), "to_dimension_id": str(dim.id), "designation": dim.designation}
    audit(session, action="agent.migrate", actor_user_id=actor_user_id, target_type="agent", target_id=agent.id, details=payload)
    record_event(session, "agent.migrated", agent_id=agent.id, world_id=world.id, actor_user_id=actor_user_id, payload=payload)
    return migration


def agents_in(session: Session, *, world_id: uuid.UUID | None = None, dimension_id: uuid.UUID | None = None) -> list[Agent]:
    stmt = select(Agent).options(selectinload(Agent.identity))
    if world_id:
        stmt = stmt.where(Agent.home_world_id == world_id)
    if dimension_id:
        stmt = stmt.where(Agent.dimension_id == dimension_id)
    return list(session.scalars(stmt.order_by(Agent.created_at)))


# --------------------------------------------------------------------------- life support


def _ensure_idle(session: Session, agent: Agent, actor_user_id: uuid.UUID) -> None:
    state = S(agent.lifecycle_state)
    if state in (S.CREATED, S.PAUSED, S.FAILED, S.COMPLETED):
        transition_agent(session, agent, S.IDLE, actor=TransitionActor.USER, actor_user_id=actor_user_id, reason="start")
    elif state is S.ARCHIVED:
        raise AppError("Archived agents cannot be started", code="archived")


def _require_reasoning(session: Session, agent: Agent) -> None:
    resolve_brain(session, agent)  # raises NoProviderError / PaidProviderBlockedError with a clear message


def run_cycle_now(session: Session, agent: Agent, *, actor_user_id: uuid.UUID, goal_id: uuid.UUID | None = None):
    _require_reasoning(session, agent)
    if goal_id is not None:
        goal_service.get_goal(session, agent.id, goal_id)
    _ensure_idle(session, agent, actor_user_id)
    if S(agent.lifecycle_state) is not S.IDLE:
        raise ConflictError(f"Agent is busy ({agent.lifecycle_state})", code="agent_busy")
    profile = resolve_mode(agent.performance_mode, agent.custom_limits)
    job = queue.enqueue(session, agent.id, source=JobSource.OWNER, priority=profile.priority + 50,
                        payload={"goal_id": str(goal_id) if goal_id else None}, requested_by_user_id=actor_user_id)
    transition_agent(session, agent, S.QUEUED, actor=TransitionActor.RUNTIME, reason="cycle requested by owner")
    agent.schedule_status = ScheduleStatus.ACTIVE.value
    return job


def start(session: Session, agent: Agent, *, actor_user_id: uuid.UUID) -> Agent:
    """Enable autonomous scheduling for this agent and queue an immediate cycle."""
    _require_reasoning(session, agent)
    _ensure_idle(session, agent, actor_user_id)
    agent.autonomy_enabled = True
    agent.next_run_at = utcnow()
    agent.schedule_status = ScheduleStatus.IDLE.value
    audit(session, action="agent.start", actor_user_id=actor_user_id, target_type="agent", target_id=agent.id)
    record_event(session, "agent.autonomy_enabled", agent_id=agent.id, actor_user_id=actor_user_id, payload={})
    return agent


def pause(session: Session, agent: Agent, *, actor_user_id: uuid.UUID, reason: str = "paused by owner") -> Agent:
    queue.cancel_open(session, agent.id, reason=reason)
    if S(agent.lifecycle_state) is not S.PAUSED:
        transition_agent(session, agent, S.PAUSED, actor=TransitionActor.USER, actor_user_id=actor_user_id, reason=reason)
    agent.schedule_status = ScheduleStatus.PAUSED.value
    return agent


def resume(session: Session, agent: Agent, *, actor_user_id: uuid.UUID) -> Agent:
    if S(agent.lifecycle_state) is not S.PAUSED:
        raise AppError("Agent is not paused", code="not_paused")
    transition_agent(session, agent, S.IDLE, actor=TransitionActor.USER, actor_user_id=actor_user_id, reason="resumed")
    agent.schedule_status = ScheduleStatus.IDLE.value if agent.autonomy_enabled else ScheduleStatus.INACTIVE.value
    if agent.autonomy_enabled:
        agent.next_run_at = utcnow()
    return agent


def stop(session: Session, agent: Agent, *, actor_user_id: uuid.UUID) -> Agent:
    """Disable autonomy and cancel any queued/running cycle."""
    agent.autonomy_enabled = False
    agent.next_run_at = None
    job = queue.cancel_open(session, agent.id, reason="stopped by owner")
    if job is not None and job.status == "cancelled" and S(agent.lifecycle_state) is S.QUEUED:
        transition_agent(session, agent, S.IDLE, actor=TransitionActor.USER, actor_user_id=actor_user_id, reason="stopped")
    agent.schedule_status = ScheduleStatus.INACTIVE.value
    audit(session, action="agent.stop", actor_user_id=actor_user_id, target_type="agent", target_id=agent.id)
    record_event(session, "agent.autonomy_disabled", agent_id=agent.id, actor_user_id=actor_user_id, payload={})
    return agent


def suspend(session: Session, agent: Agent, *, actor_user_id: uuid.UUID) -> Agent:
    """Pause and disable autonomy (requires an explicit start afterwards)."""
    agent.autonomy_enabled = False
    agent.next_run_at = None
    return pause(session, agent, actor_user_id=actor_user_id, reason="suspended by owner")


def archive(session: Session, agent: Agent, *, actor_user_id: uuid.UUID) -> Agent:
    agent.autonomy_enabled = False
    agent.next_run_at = None
    queue.cancel_open(session, agent.id, reason="archived")
    state = S(agent.lifecycle_state)
    if state in (S.QUEUED, S.THINKING, S.EXECUTING, S.WAITING_FOR_APPROVAL):
        transition_agent(session, agent, S.PAUSED, actor=TransitionActor.USER, actor_user_id=actor_user_id, reason="archiving")
    if S(agent.lifecycle_state) not in (S.ARCHIVED,):
        if S(agent.lifecycle_state) not in (S.CREATED, S.IDLE, S.PAUSED, S.FAILED, S.COMPLETED):
            raise AppError("Agent cannot be archived in its current state", code="invalid_transition")
        transition_agent(session, agent, S.ARCHIVED, actor=TransitionActor.USER, actor_user_id=actor_user_id, reason="archived")
    agent.schedule_status = ScheduleStatus.INACTIVE.value
    return agent


def reasoning_status(session: Session, agent: Agent) -> dict[str, Any]:
    try:
        brain = resolve_brain(session, agent)
    except (NoProviderError, AppError) as exc:
        return {"can_reason": False, "reason": exc.message}
    return {"can_reason": True, "provider": brain.provider.name, "model": brain.model,
            "provider_status": brain.provider.status}


def digital_age_seconds(agent: Agent) -> int:
    return int((utcnow() - agent.created_at).total_seconds()) if agent.created_at else 0


def schedule_next(agent: Agent) -> None:
    profile = resolve_mode(agent.performance_mode, agent.custom_limits)
    interval = agent.autonomy_interval_seconds or profile.interval_seconds
    agent.next_run_at = utcnow() + timedelta(seconds=interval)
    agent.schedule_status = ScheduleStatus.SLEEPING.value


def search_agents(
    session: Session, *, q: str | None = None, species: str | None = None, state: str | None = None,
    world_id: uuid.UUID | None = None, dimension_id: uuid.UUID | None = None, intelligent: bool | None = None,
    mode: str | None = None, specialization: str | None = None, include_archived: bool = True,
    limit: int = 100, offset: int = 0,
) -> tuple[list[Agent], int]:
    stmt = select(Agent)
    if q:
        stmt = stmt.where(Agent.name.ilike(f"%{q.replace('%', '').replace('_', ' ')}%"))
    if species:
        stmt = stmt.where(Agent.species == species)
    if state:
        stmt = stmt.where(Agent.lifecycle_state == state)
    elif not include_archived:
        stmt = stmt.where(Agent.lifecycle_state != S.ARCHIVED.value)
    if world_id:
        stmt = stmt.where(Agent.home_world_id == world_id)
    if dimension_id:
        stmt = stmt.where(Agent.dimension_id == dimension_id)
    if intelligent is not None:
        stmt = stmt.where(Agent.is_intelligent.is_(intelligent))
    if mode:
        stmt = stmt.where(Agent.performance_mode == mode)
    if specialization:
        stmt = stmt.where(Agent.specialization.ilike(f"%{specialization.replace('%', '')}%"))
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(stmt.options(selectinload(Agent.identity)).order_by(Agent.created_at)
                           .limit(limit).offset(offset))
    return list(rows), total


def metrics(session: Session, agent: Agent) -> dict[str, Any]:
    from nemesis.domain.models import CapabilityRequest, CognitiveCycle, ImprovementProposal

    def count(model: Any, *where: Any) -> int:
        return session.scalar(select(func.count()).select_from(model).where(model.agent_id == agent.id, *where)) or 0

    totals = session.execute(select(func.coalesce(func.sum(CognitiveCycle.model_calls), 0),
                                    func.coalesce(func.sum(CognitiveCycle.input_tokens + CognitiveCycle.output_tokens), 0),
                                    func.coalesce(func.avg(CognitiveCycle.duration_ms), 0))
                             .where(CognitiveCycle.agent_id == agent.id)).one()
    return {
        "cycles_completed": agent.cycles_completed, "cycles_failed": agent.cycles_failed,
        "cycles_total": count(CognitiveCycle), "model_calls_total": int(totals[0]), "tokens_total": int(totals[1]),
        "avg_cycle_ms": int(totals[2] or 0), "memories": count(AgentMemory),
        "goals_active": count(AgentGoal, AgentGoal.status == GoalStatus.ACTIVE.value),
        "goals_completed": count(AgentGoal, AgentGoal.status == GoalStatus.COMPLETED.value),
        "capability_requests_open": count(CapabilityRequest, CapabilityRequest.status == "open"),
        "improvement_proposals": count(ImprovementProposal),
        "digital_age_seconds": digital_age_seconds(agent),
    }
