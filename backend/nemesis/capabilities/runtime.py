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
    # Phase 03 (filled in by the execution broker)
    execution_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    authorization_id: uuid.UUID | None = None
    deadline: float | None = None  # time.monotonic() deadline
    cancel: Callable[[], bool] | None = None  # True => stop as soon as possible
    mode: str | None = None  # performance mode used to size research budgets

    def cancelled(self) -> bool:
        return bool(self.cancel and self.cancel())

    def remaining(self, default: float) -> float:
        if self.deadline is None:
            return default
        return max(0.0, min(default, self.deadline - time.monotonic()))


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
    # Phase 03 — Universal Capability Engine metadata
    category: str = "agent_collaboration"
    agent_permissions: tuple[str, ...] = ("internal.self",)  # agent-scope permissions (autonomy policies)
    dependencies: tuple[str, ...] = ()
    estimated_cost: dict[str, Any] = field(default_factory=lambda: {"currency": "none", "amount": 0})
    timeout_seconds: int = 30
    supports_cancellation: bool = False
    license: str = "internal"
    provenance: dict[str, Any] = field(default_factory=lambda: {"origin": "nemesis-core"})
    compatibility: dict[str, Any] = field(default_factory=dict)
    risk_level: str = "low"
    requires_network: bool = False
    requires_sandbox: bool = False
    # Non-empty => restricted action: agents must obtain owner authorization per use.
    restricted_scope: str = ""
    # Long-running/networked handlers run "isolated": signature (ctx, args) and
    # they manage their own short transactions (no locks held across slow I/O).
    isolated: bool = False
    output_model: type[BaseModel] | None = None
    # Returns (available, reason). Evaluated at invocation time.
    availability_check: Callable[[], tuple[bool, str]] | None = None
    installation_status: str = "builtin"
    owner: str = "system"
    source: str = "builtin"
    is_paid: bool = False

    def current_availability(self) -> tuple[bool, str]:
        if self.availability != "available":
            return False, f"capability is {self.availability}"
        if self.availability_check is not None:
            try:
                return self.availability_check()
            except Exception as exc:  # pragma: no cover - defensive
                return False, f"availability check failed: {type(exc).__name__}"
        return True, ""

    def output_json_schema(self) -> dict[str, Any]:
        return self.output_model.model_json_schema() if self.output_model else self.output_schema

    def describe(self) -> dict[str, Any]:
        ok, reason = self.current_availability()
        return {
            "id": self.id, "name": self.name, "description": self.description, "version": self.version,
            "category": self.category, "input_schema": self.input_model.model_json_schema(),
            "output_schema": self.output_json_schema(), "required_permission": self.required_permission,
            "agent_permissions": list(self.agent_permissions), "execution_handler": self.handler_ref,
            "dependencies": list(self.dependencies), "resource_requirements": self.resource_requirements,
            "estimated_cost": self.estimated_cost, "timeout_seconds": self.timeout_seconds,
            "supports_cancellation": self.supports_cancellation, "trust_status": self.trust_status,
            "availability": "available" if ok else ("unavailable" if self.availability == "available" else self.availability),
            "availability_reason": reason, "validation_status": self.validation_status, "license": self.license,
            "provenance": self.provenance, "compatibility": self.compatibility, "risk_level": self.risk_level,
            "requires_network": self.requires_network, "requires_sandbox": self.requires_sandbox,
            "restricted_scope": self.restricted_scope, "requires_owner_authorization": bool(self.restricted_scope),
            "installation_status": self.installation_status, "owner": self.owner, "source": self.source,
            "is_paid": self.is_paid,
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
        if value.strip().lower() in CORE_CAPABILITIES:
            raise ValueError("capability_name must name the MISSING capability you need (e.g. web.research), "
                             "not one that already exists")
        return value


def _request_capability(session: Session, ctx: CapabilityContext, args: RequestCapabilityIn) -> dict[str, Any]:
    from nemesis.capabilities import catalog

    name = args.capability_name.strip().lower()
    if name in {d.id for d in catalog.usable_for_agent(session, ctx.agent_id)}:
        raise AppError(f"'{name}' is already available to you; use it directly instead of requesting it",
                       code="capability_already_available")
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
    acquisition_id = None
    try:  # every request joins (or opens) one acquisition project per requirement
        from nemesis.acquisition import service as acquisition

        nested = session.begin_nested()
        project, _ = acquisition.create_or_attach(session, req.capability_name, description=description,
                                                  agent_id=ctx.agent_id, request_id=req.id)
        nested.commit()
        acquisition_id = str(project.id)
    except AppError:
        nested.rollback()  # acquisition limit reached: the request itself is still recorded
    record_event(session, "agent.capability_requested", agent_id=ctx.agent_id,
                 payload={"request_id": str(req.id), "capability": req.capability_name,
                          "acquisition_project_id": acquisition_id})
    return {"request_id": str(req.id), "status": req.status, "duplicate": False,
            "acquisition_project_id": acquisition_id}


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
    _category = {"profile.read": "agent_self", "memory.read_own": "memory", "memory.search": "memory",
                 "goal.create": "planning", "task.propose": "planning", "message.send": "communication",
                 "capability.request": "technology_acquisition", "improvement.propose": "nemesis_development"}[_defn.id]
    register(CapabilityDefinition(**{**_defn.__dict__, "handler_ref": f"{__name__}.{_defn.handler.__name__}",
                                     "category": _category, "provenance": {"origin": "nemesis-core", "phase": "02"}}))

DEFAULT_GRANTS = tuple(REGISTRY)
CORE_CAPABILITIES = frozenset(DEFAULT_GRANTS)  # the Phase 02 internal set (always granted to new agents)


def granted_ids(session: Session, agent_id: uuid.UUID) -> list[str]:
    return sorted(session.scalars(select(AgentCapability.capability_key).where(
        AgentCapability.agent_id == agent_id, AgentCapability.status == CapabilityStatus.GRANTED.value)))


def grant(session: Session, agent_id: uuid.UUID, capability_id: str, *, actor_user_id: uuid.UUID | None) -> AgentCapability:
    from nemesis.capabilities import catalog

    defn = catalog.resolve(session, capability_id)
    if defn is None:
        raise AppError(f"Unknown capability '{capability_id}'", code="unknown_capability")
    if defn.restricted_scope:
        raise AppError("Restricted capabilities cannot be granted permanently; they need per-use owner authorization",
                       code="restricted_capability")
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
    """Capabilities this agent may use now (explicit grants + autonomy policy), via the catalogue."""
    from nemesis.capabilities import catalog

    return catalog.usable_for_agent(session, agent_id)


def execute(session: Session, ctx: CapabilityContext, capability_id: str, arguments: dict[str, Any]) -> TaskResult:
    """Run one capability through the central execution broker (Phase 03).

    Never raises for expected failures; returns a TaskResult."""
    from nemesis.capabilities import broker

    return broker.invoke(session, ctx, capability_id, arguments)
