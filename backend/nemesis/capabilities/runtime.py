"""Functional capability registry (Phase 02).

Every capability is: registered with input/output schema, version and trust
status; permission-checked per agent (``AgentCapability`` grants);
budget-checked; validated; executed through backend services only; audited.

Scope rule: a capability always acts on the *calling* agent. The agent id is
taken from the execution context, never from model-provided arguments, so an
agent cannot read or write another agent's memories, goals or profile.

There is intentionally no shell, file-system, network, dependency installation
or host access capability in Phase 02.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.cognition import goals as goal_service
from nemesis.cognition import messaging
from nemesis.cognition.schemas import CapabilityRequestSpec, ImprovementProposalSpec, TaskResult
from nemesis.core.errors import AppError
from nemesis.domain.enums import CapabilityStatus, GoalCategory, MemoryKind, RequestStatus, TaskStatus
from nemesis.domain.models import Agent, AgentCapability, AgentTask, CapabilityRequest, ImprovementProposal
from nemesis.events.service import record_event
from nemesis.memory import service as memory
from nemesis.resources import budget

logger = logging.getLogger("nemesis.capabilities")


@dataclass(frozen=True)
class CapabilityContext:
    agent_id: uuid.UUID
    cycle_id: uuid.UUID | None = None
    goal_id: uuid.UUID | None = None
    actor: str = "agent"  # agent (runtime) | owner (manual invocation)
    actor_user_id: uuid.UUID | None = None


@dataclass(frozen=True)
class CapabilityDefinition:
    id: str
    name: str
    description: str
    version: str
    input_model: type[BaseModel]
    handler: Callable[[Session, CapabilityContext, Any], dict[str, Any]]
    required_permission: str
    output_schema: dict[str, Any] = field(default_factory=dict)
    resource_requirements: dict[str, Any] = field(default_factory=lambda: {"model_calls": 0, "capability_calls": 1})
    trust_status: str = "internal_trusted"
    availability: str = "available"
    validation_status: str = "tested"
    handler_ref: str = ""

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "description": self.description, "version": self.version,
            "input_schema": self.input_model.model_json_schema(), "output_schema": self.output_schema,
            "required_permission": self.required_permission, "execution_handler": self.handler_ref,
            "resource_requirements": self.resource_requirements, "trust_status": self.trust_status,
            "availability": self.availability, "validation_status": self.validation_status,
        }


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------- handlers


class NoInput(_In):
    pass


def _read_profile(session: Session, ctx: CapabilityContext, _: NoInput) -> dict[str, Any]:
    from nemesis.genesis.dna import current_dna

    agent = session.get(Agent, ctx.agent_id)
    assert agent is not None
    dna = current_dna(session, agent.id)
    ident = agent.identity
    return {
        "id": str(agent.id), "name": agent.name, "species": agent.species, "specialization": agent.specialization,
        "potential_specializations": agent.potential_specializations, "performance_mode": agent.performance_mode,
        "lifecycle_state": agent.lifecycle_state, "world_id": str(agent.home_world_id) if agent.home_world_id else None,
        "dimension_id": str(agent.dimension_id) if agent.dimension_id else None,
        "biography": ident.biography if ident else "", "interests": ident.interests if ident else [],
        "motivations": ident.motivations if ident else [], "dna": dna.traits if dna else None,
        "granted_capabilities": granted_ids(session, agent.id),
    }


class ReadMemoriesIn(_In):
    kinds: list[MemoryKind] = Field(default_factory=list, max_length=6)
    limit: int = Field(default=10, ge=1, le=20)


def _read_memories(session: Session, ctx: CapabilityContext, args: ReadMemoriesIn) -> dict[str, Any]:
    rows = memory.list_memories(session, ctx.agent_id, kinds=[k.value for k in args.kinds] or None, limit=args.limit)
    return {"memories": [{"kind": m.kind, "content": m.content, "trust": m.trust, "importance": m.importance} for m in rows]}


class SearchMemoriesIn(_In):
    query: str = Field(min_length=1, max_length=300)
    kinds: list[MemoryKind] = Field(default_factory=list, max_length=6)
    limit: int = Field(default=8, ge=1, le=20)


def _search_memories(session: Session, ctx: CapabilityContext, args: SearchMemoriesIn) -> dict[str, Any]:
    rows = memory.search(session, ctx.agent_id, args.query, kinds=[k.value for k in args.kinds] or None, limit=args.limit)
    return {"memories": [{"kind": m.kind, "content": m.content, "trust": m.trust, "importance": m.importance} for m in rows]}


class CreateGoalIn(_In):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=1200)
    category: GoalCategory
    priority: int = Field(default=5, ge=1, le=10)
    success_criteria: str = Field(default="", max_length=1200)
    parent_goal_id: uuid.UUID | None = None


def _create_goal(session: Session, ctx: CapabilityContext, args: CreateGoalIn) -> dict[str, Any]:
    goal = goal_service.create_goal(session, ctx.agent_id, title=args.title, description=args.description,
                                    category=args.category.value, priority=args.priority,
                                    success_criteria=args.success_criteria, parent_goal_id=args.parent_goal_id,
                                    source="agent")
    return {"goal_id": str(goal.id), "status": goal.status}


class ProposeTaskIn(_In):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=1200)
    goal_id: uuid.UUID | None = None
    priority: int = Field(default=5, ge=1, le=10)


def _propose_task(session: Session, ctx: CapabilityContext, args: ProposeTaskIn) -> dict[str, Any]:
    goal_id = args.goal_id or ctx.goal_id
    if goal_id is not None:
        goal_service.get_goal(session, ctx.agent_id, goal_id)  # must be the agent's own goal
    open_proposals = session.scalars(select(AgentTask.title).where(
        AgentTask.agent_id == ctx.agent_id, AgentTask.status == TaskStatus.PROPOSED.value)).all()
    if args.title.strip().lower() in {t.lower() for t in open_proposals}:
        raise AppError("A task proposal with this title is already open", code="duplicate_proposal")
    task = AgentTask(agent_id=ctx.agent_id, title=args.title.strip(), description=args.description, goal_id=goal_id,
                     priority=args.priority, status=TaskStatus.PROPOSED.value, proposed_by="agent", cycle_id=ctx.cycle_id,
                     requires_approval=True)
    session.add(task)
    session.flush()
    return {"task_id": str(task.id), "status": task.status}


class SendMessageIn(_In):
    recipient_agent_id: uuid.UUID
    content: str = Field(min_length=1, max_length=4000)
    thread_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None


def _send_message(session: Session, ctx: CapabilityContext, args: SendMessageIn) -> dict[str, Any]:
    msg = messaging.send(session, ctx.agent_id, args.recipient_agent_id, args.content, thread_id=args.thread_id,
                         task_id=args.task_id, cycle_id=ctx.cycle_id)
    return {"message_id": str(msg.id), "thread_id": str(msg.thread_id), "status": msg.status}


class RequestCapabilityIn(CapabilityRequestSpec):
    model_config = ConfigDict(extra="forbid")
    goal_id: uuid.UUID | None = None

    @field_validator("capability_name")
    @classmethod
    def _must_be_missing(cls, value: str) -> str:
        if value.strip().lower() in REGISTRY:
            raise ValueError("capability_name must name the MISSING capability you need (e.g. web.research), "
                             "not one that already exists")
        return value


def _request_capability(session: Session, ctx: CapabilityContext, args: RequestCapabilityIn) -> dict[str, Any]:
    return record_capability_request(session, ctx, args.capability_name, args.description, args.justification,
                                     args.goal_id or ctx.goal_id)


def record_capability_request(session: Session, ctx: CapabilityContext, name: str, description: str,
                              justification: str, goal_id: uuid.UUID | None) -> dict[str, Any]:
    if goal_id is not None:
        try:
            goal_service.get_goal(session, ctx.agent_id, goal_id)
        except AppError:
            goal_id = None
    existing = session.scalar(select(CapabilityRequest).where(
        CapabilityRequest.agent_id == ctx.agent_id, CapabilityRequest.status == RequestStatus.OPEN.value,
        func.lower(CapabilityRequest.capability_name) == name.strip().lower()))
    if existing is not None:
        return {"request_id": str(existing.id), "status": existing.status, "duplicate": True}
    req = CapabilityRequest(agent_id=ctx.agent_id, goal_id=goal_id, cycle_id=ctx.cycle_id, capability_name=name.strip(),
                            description=description, justification=justification)
    session.add(req)
    session.flush()
    memory.remember(session, ctx.agent_id, kind=MemoryKind.GOAL,
                    content=f"Requested missing capability '{req.capability_name}': {justification[:300]}",
                    source=f"capability_request:{req.id}", importance=0.7, confidence=1.0,
                    trust=memory.MemoryTrust.SYSTEM_OBSERVED)
    record_event(session, "agent.capability_requested", agent_id=ctx.agent_id,
                 payload={"request_id": str(req.id), "capability": req.capability_name})
    return {"request_id": str(req.id), "status": req.status, "duplicate": False}


class ProposeImprovementIn(ImprovementProposalSpec):
    model_config = ConfigDict(extra="forbid")


def _propose_improvement(session: Session, ctx: CapabilityContext, args: ProposeImprovementIn) -> dict[str, Any]:
    proposal = record_improvement(session, ctx, args)
    return {"proposal_id": str(proposal.id), "status": proposal.status}


def record_improvement(session: Session, ctx: CapabilityContext, spec: ImprovementProposalSpec) -> ImprovementProposal:
    p = ImprovementProposal(agent_id=ctx.agent_id, cycle_id=ctx.cycle_id, limitation_type=spec.limitation_type.value,
                            limitation=spec.limitation, evidence=list(spec.evidence),
                            proposed_improvement=spec.proposed_improvement,
                            required_capabilities=list(spec.required_capabilities), expected_benefit=spec.expected_benefit,
                            required_resources=spec.required_resources, risks=spec.risks,
                            validation_criteria=list(spec.validation_criteria))
    session.add(p)
    session.flush()
    record_event(session, "agent.improvement_proposed", agent_id=ctx.agent_id,
                 payload={"proposal_id": str(p.id), "limitation_type": p.limitation_type})
    return p


# ----------------------------------------------------------------- registry

REGISTRY: dict[str, CapabilityDefinition] = {}


def register(defn: CapabilityDefinition) -> None:
    if defn.id in REGISTRY:
        raise ValueError(f"Capability {defn.id} already registered")
    REGISTRY[defn.id] = defn


for _defn in [
    CapabilityDefinition("profile.read", "Read own profile", "Read this agent's own profile, DNA, location and grants.",
                         "1.0", NoInput, _read_profile, "profile.read", {"type": "object"}),
    CapabilityDefinition("memory.read_own", "Read own memories", "List this agent's most recent memories.", "1.0",
                         ReadMemoriesIn, _read_memories, "memory.read_own", {"memories": "list"}),
    CapabilityDefinition("memory.search", "Search own memories", "Full-text search over this agent's own memories.",
                         "1.0", SearchMemoriesIn, _search_memories, "memory.search", {"memories": "list"}),
    CapabilityDefinition("goal.create", "Create goal", "Create a goal or sub-goal for this agent (top-level agent goals "
                         "start as proposals for the owner).", "1.0", CreateGoalIn, _create_goal, "goal.create",
                         {"goal_id": "uuid", "status": "str"}),
    CapabilityDefinition("task.propose", "Propose task", "Record a task proposal for owner review.", "1.0",
                         ProposeTaskIn, _propose_task, "task.propose", {"task_id": "uuid", "status": "str"}),
    CapabilityDefinition("message.send", "Send internal message", "Send an internal message to another NEMESIS agent "
                         "(rate limited; never external).", "1.0", SendMessageIn, _send_message, "message.send",
                         {"message_id": "uuid"}),
    CapabilityDefinition("capability.request", "Request missing capability", "Record a capability you need that is NOT "
                         "listed here; capability_name is the missing capability, e.g. web.research or image.generate.", "1.0", RequestCapabilityIn, _request_capability, "capability.request",
                         {"request_id": "uuid"}),
    CapabilityDefinition("improvement.propose", "Propose improvement", "Record a structured self-improvement proposal.",
                         "1.0", ProposeImprovementIn, _propose_improvement, "improvement.propose", {"proposal_id": "uuid"}),
]:
    register(CapabilityDefinition(**{**_defn.__dict__, "handler_ref": f"{__name__}.{_defn.handler.__name__}"}))

DEFAULT_GRANTS = tuple(REGISTRY)


def granted_ids(session: Session, agent_id: uuid.UUID) -> list[str]:
    return sorted(session.scalars(select(AgentCapability.capability_key).where(
        AgentCapability.agent_id == agent_id, AgentCapability.status == CapabilityStatus.GRANTED.value)))


def grant(session: Session, agent_id: uuid.UUID, capability_id: str, *, actor_user_id: uuid.UUID | None) -> AgentCapability:
    defn = REGISTRY.get(capability_id)
    if defn is None:
        raise AppError(f"Unknown capability '{capability_id}'", code="unknown_capability")
    row = session.scalar(select(AgentCapability).where(AgentCapability.agent_id == agent_id,
                                                       AgentCapability.capability_key == capability_id))
    if row is None:
        row = AgentCapability(agent_id=agent_id, capability_key=capability_id, capability_version=defn.version)
        session.add(row)
    row.status = CapabilityStatus.GRANTED.value
    row.granted_by_user_id = actor_user_id
    session.flush()
    audit(session, action="capability.grant", actor_user_id=actor_user_id, actor_type="user" if actor_user_id else "system",
          target_type="agent", target_id=agent_id, details={"capability": capability_id})
    return row


def revoke(session: Session, agent_id: uuid.UUID, capability_id: str, *, actor_user_id: uuid.UUID) -> None:
    row = session.scalar(select(AgentCapability).where(AgentCapability.agent_id == agent_id,
                                                       AgentCapability.capability_key == capability_id))
    if row is None:
        raise AppError("Capability not assigned", code="not_assigned")
    row.status = CapabilityStatus.REVOKED.value
    audit(session, action="capability.revoke", actor_user_id=actor_user_id, target_type="agent", target_id=agent_id,
          details={"capability": capability_id})
    record_event(session, "security.permission_changed", agent_id=agent_id, actor_user_id=actor_user_id,
                 payload={"capability": capability_id, "to": "revoked"})


def available_for(session: Session, agent_id: uuid.UUID) -> list[CapabilityDefinition]:
    granted = set(granted_ids(session, agent_id))
    return [d for d in REGISTRY.values() if d.id in granted and d.availability == "available"]


def execute(session: Session, ctx: CapabilityContext, capability_id: str, arguments: dict[str, Any]) -> TaskResult:
    """Run one capability. Never raises for expected failures; returns a TaskResult."""
    started = time.perf_counter()

    def done(ok: bool, output: Any = None, error: str | None = None, code: str | None = None) -> TaskResult:
        result = TaskResult(capability=capability_id, ok=ok, output=output, error=error, error_code=code,
                            duration_ms=int((time.perf_counter() - started) * 1000))
        audit(session, action="capability.execute", actor_type=ctx.actor, actor_user_id=ctx.actor_user_id,
              outcome="success" if ok else ("denied" if code in ("permission_denied", "budget_exceeded") else "error"),
              target_type="agent", target_id=ctx.agent_id,
              details={"capability": capability_id, "cycle_id": str(ctx.cycle_id) if ctx.cycle_id else None,
                       "error_code": code})
        return result

    defn = REGISTRY.get(capability_id)
    if defn is None:
        return done(False, error=f"Capability '{capability_id}' does not exist in the registry", code="unknown_capability")
    if defn.availability != "available":
        return done(False, error="Capability is not available", code="unavailable")
    if capability_id not in granted_ids(session, ctx.agent_id):
        return done(False, error="Agent is not permitted to use this capability", code="permission_denied")
    try:
        budget.check_capability_call(session, ctx.agent_id)
    except budget.BudgetExceededError as exc:
        return done(False, error=exc.message, code="budget_exceeded")
    try:
        args = defn.input_model.model_validate(arguments or {})
    except ValidationError as exc:
        return done(False, error=f"Invalid arguments: {exc.errors()[0].get('msg', 'invalid')}"[:300], code="invalid_arguments")
    savepoint = session.begin_nested()
    try:
        output = defn.handler(session, ctx, args)
        savepoint.commit()
    except AppError as exc:
        savepoint.rollback()
        budget.charge_capability_call(session, ctx.agent_id)
        return done(False, error=exc.message, code=exc.code)
    except Exception as exc:  # unexpected: record safely, never crash the cycle
        savepoint.rollback()
        logger.exception("capability_failed", extra={"capability": capability_id})
        budget.charge_capability_call(session, ctx.agent_id)
        return done(False, error=f"Internal error ({type(exc).__name__})", code="internal_error")
    budget.charge_capability_call(session, ctx.agent_id)
    return done(True, output=output)
