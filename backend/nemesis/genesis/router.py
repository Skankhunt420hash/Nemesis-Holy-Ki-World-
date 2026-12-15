"""Genesis Engine API: everything scoped to one agent beyond the basic record.

Routes commit explicitly; services never commit. Every state change is audited
by the service layer.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.agents.router import agent_out
from nemesis.agents.service import get_agent
from nemesis.audit.service import audit
from nemesis.capabilities import runtime as caps
from nemesis.cognition import goals as goal_service
from nemesis.cognition import messaging
from nemesis.cognition.modes import describe_all
from nemesis.communication import chat
from nemesis.core.database import get_db
from nemesis.core.errors import AppError, NotFoundError
from nemesis.domain.enums import GoalCategory, GoalStatus, MemoryKind, MemoryTrust, ProposalStatus, RequestStatus
from nemesis.domain.models import (
    Agent,
    AgentMigration,
    AgentTask,
    CapabilityRequest,
    CognitiveCycle,
    ImprovementProposal,
    SchedulerJob,
)
from nemesis.events.service import record_event
from nemesis.genesis import dna as dna_service
from nemesis.genesis import service as genesis
from nemesis.genesis.schemas import (
    SPECIES_PRESETS,
    AgentOut,
    AgentUpdate,
    BudgetConfig,
    CloneRequest,
    LocationUpdate,
)
from nemesis.memory import service as memory
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission

router = APIRouter(tags=["genesis"])
A = "/agents/{agent_id}"

READ = Depends(require(Permission.AGENTS_READ))
WRITE = Depends(require(Permission.AGENTS_WRITE))
CONTROL = Depends(require(Permission.AGENTS_CONTROL))


def _intelligent(db: Session, agent_id: uuid.UUID) -> Agent:
    agent = get_agent(db, agent_id)
    if not agent.is_intelligent:
        raise AppError("Ordinary simulated creatures have no cognition, DNA or memory", code="not_intelligent")
    return agent


# --------------------------------------------------------------------------- catalogue


@router.get("/genesis/species")
def species(_: Principal = READ) -> dict[str, Any]:
    return {"presets": SPECIES_PRESETS, "custom_pattern": "^[a-z0-9_-]{1,64}$",
            "note": "Species is a label. Intelligent agents of every species share the same cognitive runtime."}


@router.get("/genesis/modes")
def modes(_: Principal = READ) -> dict[str, Any]:
    return {"modes": describe_all(),
            "note": "Modes change limits (calls, operations, runtime, frequency, priority). "
                    "No speed-up is claimed beyond what the configured model provides."}


@router.get("/genesis/capabilities")
def capability_registry(_: Principal = READ) -> list[dict[str, Any]]:
    return [d.describe() for d in caps.REGISTRY.values()]


@router.get("/genesis/dna-schema")
def dna_schema(_: Principal = READ) -> dict[str, Any]:
    return {"schema": dna_service.DigitalDNA.model_json_schema(), "default": dna_service.DigitalDNA().model_dump(mode="json")}


# --------------------------------------------------------------------------- profile


@router.patch(A, response_model=AgentOut)
def update_agent(agent_id: uuid.UUID, body: AgentUpdate, principal: Principal = WRITE,
                 db: Session = Depends(get_db)) -> AgentOut:
    agent = genesis.update_agent(db, get_agent(db, agent_id), body, actor_user_id=principal.user.id)
    db.commit()
    return agent_out(get_agent(db, agent.id))


@router.get(A + "/reasoning")
def reasoning(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    return genesis.reasoning_status(db, get_agent(db, agent_id))


@router.get(A + "/metrics")
def metrics(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    return genesis.metrics(db, get_agent(db, agent_id))


@router.get(A + "/budget")
def get_budget(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    get_agent(db, agent_id)
    return genesis.budget_view(db, agent_id)


@router.put(A + "/budget")
def put_budget(agent_id: uuid.UUID, body: BudgetConfig, principal: Principal = CONTROL,
               db: Session = Depends(get_db)) -> dict[str, Any]:
    result = genesis.set_budget(db, get_agent(db, agent_id), body.model_dump(), actor_user_id=principal.user.id)
    db.commit()
    return result


# --------------------------------------------------------------------------- DNA


def _dna_row(row: Any) -> dict[str, Any]:
    return {"id": str(row.id), "version": row.version, "schema_version": row.schema_version, "traits": row.traits,
            "source": row.source, "change_note": row.change_note, "created_at": row.created_at.isoformat()}


class DNAUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dna: dna_service.DigitalDNA
    note: str = Field(default="", max_length=300)


@router.get(A + "/dna")
def get_dna(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    _intelligent(db, agent_id)
    return _dna_row(dna_service.require_dna(db, agent_id))


@router.get(A + "/dna/history")
def dna_history(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    _intelligent(db, agent_id)
    return [_dna_row(r) for r in dna_service.dna_history(db, agent_id)]


@router.put(A + "/dna")
def put_dna(agent_id: uuid.UUID, body: DNAUpdate, principal: Principal = WRITE, db: Session = Depends(get_db)) -> dict[str, Any]:
    _intelligent(db, agent_id)
    row = dna_service.write_dna(db, agent_id, body.dna, source="edit", note=body.note, actor_user_id=principal.user.id)
    db.commit()
    return _dna_row(row)


@router.get(A + "/dna/export")
def export_dna(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    _intelligent(db, agent_id)
    return dna_service.export_dna(dna_service.require_dna(db, agent_id))


@router.post(A + "/dna/import")
def import_dna(agent_id: uuid.UUID, document: dict[str, Any], principal: Principal = WRITE,
               db: Session = Depends(get_db)) -> dict[str, Any]:
    _intelligent(db, agent_id)
    dna = dna_service.parse_import(document)
    row = dna_service.write_dna(db, agent_id, dna, source="import", note="imported", actor_user_id=principal.user.id)
    db.commit()
    return _dna_row(row)


@router.post(A + "/dna/copy-from/{source_id}")
def copy_dna(agent_id: uuid.UUID, source_id: uuid.UUID, principal: Principal = WRITE,
             db: Session = Depends(get_db)) -> dict[str, Any]:
    _intelligent(db, agent_id)
    _intelligent(db, source_id)
    src = dna_service.require_dna(db, source_id)
    row = dna_service.write_dna(db, agent_id, dna_service.DigitalDNA.model_validate(src.traits), source="clone",
                                note=f"copied from {source_id}", actor_user_id=principal.user.id)
    db.commit()
    return _dna_row(row)


# --------------------------------------------------------------------------- goals & tasks


class GoalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=2000)
    category: GoalCategory
    priority: int = Field(default=5, ge=1, le=10)
    success_criteria: str = Field(default="", max_length=2000)
    parent_goal_id: uuid.UUID | None = None


class GoalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    priority: int | None = Field(default=None, ge=1, le=10)
    success_criteria: str | None = Field(default=None, max_length=2000)


class GoalStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: GoalStatus
    reason: str = Field(default="", max_length=500)


@router.get(A + "/goals")
def list_goals(agent_id: uuid.UUID, status: list[GoalStatus] | None = Query(None), _: Principal = READ,
               db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    return [goal_service.serialize(g) for g in goal_service.list_goals(db, agent_id, [s.value for s in status] if status else None)]


@router.post(A + "/goals", status_code=201)
def create_goal(agent_id: uuid.UUID, body: GoalCreate, principal: Principal = WRITE,
                db: Session = Depends(get_db)) -> dict[str, Any]:
    _intelligent(db, agent_id)
    goal = goal_service.create_goal(db, agent_id, title=body.title, description=body.description,
                                    category=body.category.value, priority=body.priority,
                                    success_criteria=body.success_criteria, parent_goal_id=body.parent_goal_id,
                                    source="owner", actor_user_id=principal.user.id)
    db.commit()
    return goal_service.serialize(goal)


@router.patch(A + "/goals/{goal_id}")
def update_goal(agent_id: uuid.UUID, goal_id: uuid.UUID, body: GoalUpdate, principal: Principal = WRITE,
                db: Session = Depends(get_db)) -> dict[str, Any]:
    goal = goal_service.get_goal(db, agent_id, goal_id)
    goal = goal_service.update_goal(db, goal, body.model_dump(exclude_unset=True), actor_user_id=principal.user.id)
    db.commit()
    return goal_service.serialize(goal)


@router.post(A + "/goals/{goal_id}/status")
def goal_status(agent_id: uuid.UUID, goal_id: uuid.UUID, body: GoalStatusChange, principal: Principal = WRITE,
                db: Session = Depends(get_db)) -> dict[str, Any]:
    goal = goal_service.get_goal(db, agent_id, goal_id)
    goal = goal_service.set_status(db, goal, body.status.value, reason=body.reason, actor_user_id=principal.user.id)
    db.commit()
    return goal_service.serialize(goal)


def _task(t: AgentTask) -> dict[str, Any]:
    return {"id": str(t.id), "title": t.title, "description": t.description, "status": t.status,
            "priority": t.priority, "proposed_by": t.proposed_by, "goal_id": str(t.goal_id) if t.goal_id else None,
            "cycle_id": str(t.cycle_id) if t.cycle_id else None, "requires_approval": t.requires_approval,
            "created_at": t.created_at.isoformat()}


class TaskDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool


@router.get(A + "/tasks")
def list_tasks(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    rows = db.scalars(select(AgentTask).where(AgentTask.agent_id == agent_id).order_by(AgentTask.created_at.desc()).limit(200))
    return [_task(t) for t in rows]


@router.post(A + "/tasks/{task_id}/decision")
def decide_task(agent_id: uuid.UUID, task_id: uuid.UUID, body: TaskDecision, principal: Principal = CONTROL,
                db: Session = Depends(get_db)) -> dict[str, Any]:
    task = chat.decide_task(db, get_agent(db, agent_id), task_id, body.approve, user_id=principal.user.id)
    db.commit()
    return _task(task)


# --------------------------------------------------------------------------- memories


class MemoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: MemoryKind
    content: str = Field(min_length=1, max_length=8000)
    importance: float = Field(default=0.5, ge=0, le=1)
    confidential: bool = False


class MemoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str | None = Field(default=None, min_length=1, max_length=8000)
    importance: float | None = Field(default=None, ge=0, le=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    trust: MemoryTrust | None = None
    confidential: bool | None = None


MEM_READ = Depends(require(Permission.MEMORIES_READ))
MEM_WRITE = Depends(require(Permission.MEMORIES_WRITE))


@router.get(A + "/memories")
def list_memories(agent_id: uuid.UUID, kind: list[MemoryKind] | None = Query(None), limit: int = Query(100, ge=1, le=500),
                  offset: int = Query(0, ge=0), _: Principal = MEM_READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    rows = memory.list_memories(db, agent_id, kinds=[k.value for k in kind] if kind else None, limit=limit, offset=offset)
    return [memory.serialize(m) for m in rows]


@router.get(A + "/memories/search")
def search_memories(agent_id: uuid.UUID, q: str = Query(min_length=1, max_length=500),
                    kind: list[MemoryKind] | None = Query(None), limit: int = Query(10, ge=1, le=50),
                    _: Principal = MEM_READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    rows = memory.search(db, agent_id, q, kinds=[k.value for k in kind] if kind else None, limit=limit, touch=False)
    return [memory.serialize(m) for m in rows]


@router.get(A + "/memories/export")
def export_memories(agent_id: uuid.UUID, principal: Principal = MEM_READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    agent = get_agent(db, agent_id)
    items = memory.export_memories(db, agent_id)
    audit(db, action="memory.export", actor_user_id=principal.user.id, target_type="agent", target_id=agent.id,
          details={"count": len(items)})
    db.commit()
    return {"format": "nemesis.memories", "schema_version": "1", "agent_id": str(agent.id), "agent_name": agent.name,
            "memories": items}


@router.post(A + "/memories", status_code=201)
def create_memory(agent_id: uuid.UUID, body: MemoryCreate, principal: Principal = MEM_WRITE,
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    _intelligent(db, agent_id)
    mem, created = memory.remember(db, agent_id, kind=body.kind, content=body.content, source="owner",
                                   importance=body.importance, confidence=1.0, trust=MemoryTrust.OWNER_PROVIDED,
                                   confidential=body.confidential)
    audit(db, action="memory.create", actor_user_id=principal.user.id, target_type="agent_memory", target_id=mem.id,
          details={"agent_id": str(agent_id), "kind": body.kind.value, "duplicate": not created})
    db.commit()
    return {**memory.serialize(mem), "duplicate": not created}


@router.patch(A + "/memories/{memory_id}")
def update_memory(agent_id: uuid.UUID, memory_id: uuid.UUID, body: MemoryUpdate, principal: Principal = MEM_WRITE,
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    mem = memory.update_memory(db, agent_id, memory_id, body.model_dump(exclude_unset=True),
                               actor_user_id=principal.user.id)
    db.commit()
    return memory.serialize(mem)


@router.delete(A + "/memories/{memory_id}", status_code=204)
def delete_memory(agent_id: uuid.UUID, memory_id: uuid.UUID, principal: Principal = MEM_WRITE,
                  db: Session = Depends(get_db)) -> None:
    memory.delete_memory(db, agent_id, memory_id, actor_user_id=principal.user.id)
    db.commit()


# --------------------------------------------------------------------------- capabilities


class ManualExecute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.get(A + "/capabilities")
def agent_capabilities(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    from nemesis.capabilities import catalog

    agent = get_agent(db, agent_id)
    granted = set(caps.granted_ids(db, agent_id))
    view = {v["id"]: v for v in catalog.agent_view(db, agent)}
    out = []
    for key, v in view.items():
        defn = catalog.resolve(db, key)
        out.append({**(defn.describe() if defn else {}), "granted": key in granted, "agent_status": v["status"],
                    "agent_status_detail": v["detail"], "source": v["source"]})
    db.commit()  # catalogue sync
    return out


@router.post(A + "/capabilities/{capability_id}/grant")
def grant_capability(agent_id: uuid.UUID, capability_id: str, principal: Principal = Depends(require(Permission.CAPABILITIES_MANAGE)),
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    _intelligent(db, agent_id)
    caps.grant(db, agent_id, capability_id, actor_user_id=principal.user.id)
    record_event(db, "security.permission_changed", agent_id=agent_id, actor_user_id=principal.user.id,
                 payload={"capability": capability_id, "to": "granted"})
    db.commit()
    return {"granted": caps.granted_ids(db, agent_id)}


@router.delete(A + "/capabilities/{capability_id}")
def revoke_capability(agent_id: uuid.UUID, capability_id: str, principal: Principal = Depends(require(Permission.CAPABILITIES_MANAGE)),
                      db: Session = Depends(get_db)) -> dict[str, Any]:
    get_agent(db, agent_id)
    caps.revoke(db, agent_id, capability_id, actor_user_id=principal.user.id)
    db.commit()
    return {"granted": caps.granted_ids(db, agent_id)}


@router.post(A + "/capabilities/{capability_id}/execute")
def execute_capability(agent_id: uuid.UUID, capability_id: str, body: ManualExecute, principal: Principal = CONTROL,
                       db: Session = Depends(get_db)) -> dict[str, Any]:
    """Owner-invoked capability on the agent's behalf (same checks as the runtime)."""
    _intelligent(db, agent_id)
    ctx = caps.CapabilityContext(agent_id=agent_id, actor="owner", actor_user_id=principal.user.id)
    result = caps.execute(db, ctx, capability_id, body.arguments)
    db.commit()
    return result.model_dump(mode="json")


def _cap_request(r: CapabilityRequest) -> dict[str, Any]:
    return {"id": str(r.id), "capability_name": r.capability_name, "description": r.description,
            "justification": r.justification, "status": r.status, "goal_id": str(r.goal_id) if r.goal_id else None,
            "cycle_id": str(r.cycle_id) if r.cycle_id else None, "created_at": r.created_at.isoformat()}


def _proposal(p: ImprovementProposal) -> dict[str, Any]:
    return {"id": str(p.id), "limitation_type": p.limitation_type, "limitation": p.limitation, "evidence": p.evidence,
            "proposed_improvement": p.proposed_improvement, "required_capabilities": p.required_capabilities,
            "expected_benefit": p.expected_benefit, "required_resources": p.required_resources, "risks": p.risks,
            "validation_criteria": p.validation_criteria, "status": p.status,
            "cycle_id": str(p.cycle_id) if p.cycle_id else None, "created_at": p.created_at.isoformat()}


class RequestStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: RequestStatus


class ProposalStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ProposalStatus


@router.get(A + "/capability-requests")
def capability_requests(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    rows = db.scalars(select(CapabilityRequest).where(CapabilityRequest.agent_id == agent_id)
                      .order_by(CapabilityRequest.created_at.desc()).limit(200))
    return [_cap_request(r) for r in rows]


@router.patch(A + "/capability-requests/{request_id}")
def set_capability_request(agent_id: uuid.UUID, request_id: uuid.UUID, body: RequestStatusChange,
                           principal: Principal = Depends(require(Permission.CAPABILITIES_MANAGE)),
                           db: Session = Depends(get_db)) -> dict[str, Any]:
    """Status bookkeeping only. Fulfilling a request never grants anything by
    itself: new capabilities must be built, registered and granted explicitly."""
    row = db.get(CapabilityRequest, request_id)
    if row is None or row.agent_id != agent_id:
        raise NotFoundError("Capability request not found")
    row.status = body.status.value
    audit(db, action="capability_request.status", actor_user_id=principal.user.id, target_type="agent",
          target_id=agent_id, details={"request_id": str(row.id), "status": row.status})
    db.commit()
    return _cap_request(row)


@router.get(A + "/improvement-proposals")
def improvement_proposals(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    rows = db.scalars(select(ImprovementProposal).where(ImprovementProposal.agent_id == agent_id)
                      .order_by(ImprovementProposal.created_at.desc()).limit(200))
    return [_proposal(p) for p in rows]


@router.patch(A + "/improvement-proposals/{proposal_id}")
def set_proposal(agent_id: uuid.UUID, proposal_id: uuid.UUID, body: ProposalStatusChange,
                 principal: Principal = CONTROL, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Accepting a proposal records the decision only; nothing is self-applied."""
    row = db.get(ImprovementProposal, proposal_id)
    if row is None or row.agent_id != agent_id:
        raise NotFoundError("Improvement proposal not found")
    row.status = body.status.value
    audit(db, action="improvement.status", actor_user_id=principal.user.id, target_type="agent", target_id=agent_id,
          details={"proposal_id": str(row.id), "status": row.status})
    db.commit()
    return _proposal(row)


# --------------------------------------------------------------------------- cycles & control


def _cycle(c: CognitiveCycle, full: bool = False) -> dict[str, Any]:
    data = {"id": str(c.id), "status": c.status, "mode": c.mode, "provider_name": c.provider_name,
            "model_name": c.model_name, "goal_id": str(c.goal_id) if c.goal_id else None,
            "started_at": c.started_at.isoformat(), "finished_at": c.finished_at.isoformat() if c.finished_at else None,
            "duration_ms": c.duration_ms, "model_calls": c.model_calls, "input_tokens": c.input_tokens,
            "output_tokens": c.output_tokens, "model_latency_ms": c.model_latency_ms,
            "operations_attempted": c.operations_attempted, "operations_succeeded": c.operations_succeeded,
            "summary": c.summary, "error": c.error}
    if full:
        data.update(limits=c.limits, observation=c.observation, decision=c.decision, operations=c.operations,
                    evaluation=c.evaluation)
    return data


def _job(j: SchedulerJob | None) -> dict[str, Any] | None:
    if j is None:
        return None
    return {"id": str(j.id), "status": j.status, "source": j.source, "priority": j.priority, "attempts": j.attempts,
            "cancel_requested": j.cancel_requested, "error": j.error, "created_at": j.created_at.isoformat(),
            "kind": j.kind, "cancel_state": j.cancel_state,
            "capability": (j.payload or {}).get("capability"), "result": (j.payload or {}).get("result"),
            "started_at": j.started_at.isoformat() if j.started_at else None,
            "finished_at": j.finished_at.isoformat() if j.finished_at else None}


class RunCycle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal_id: uuid.UUID | None = None


@router.get(A + "/cycles")
def list_cycles(agent_id: uuid.UUID, limit: int = Query(50, ge=1, le=200), _: Principal = READ,
                db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    rows = db.scalars(select(CognitiveCycle).where(CognitiveCycle.agent_id == agent_id)
                      .order_by(CognitiveCycle.started_at.desc()).limit(limit))
    return [_cycle(c) for c in rows]


@router.get(A + "/cycles/{cycle_id}")
def get_cycle(agent_id: uuid.UUID, cycle_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    c = db.get(CognitiveCycle, cycle_id)
    if c is None or c.agent_id != agent_id:
        raise NotFoundError("Cycle not found")
    return _cycle(c, full=True)


@router.get(A + "/jobs")
def list_jobs(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    rows = db.scalars(select(SchedulerJob).where(SchedulerJob.agent_id == agent_id)
                      .order_by(SchedulerJob.created_at.desc()).limit(50))
    return [_job(j) for j in rows]  # type: ignore[misc]


@router.post(A + "/cycles", status_code=202)
def run_cycle(agent_id: uuid.UUID, body: RunCycle | None = None, principal: Principal = CONTROL,
              db: Session = Depends(get_db)) -> dict[str, Any]:
    """Queue one owner-requested cognitive cycle. A scheduler worker executes it."""
    agent = get_agent(db, agent_id)
    job = genesis.run_cycle_now(db, agent, actor_user_id=principal.user.id, goal_id=body.goal_id if body else None)
    audit(db, action="agent.run_cycle", actor_user_id=principal.user.id, target_type="agent", target_id=agent.id,
          details={"job_id": str(job.id)})
    db.commit()
    return {"job": _job(job), "agent": agent_out(get_agent(db, agent_id)).model_dump(mode="json")}


def _control(name: str):  # type: ignore[no-untyped-def]
    fn = getattr(genesis, name)

    def handler(agent_id: uuid.UUID, principal: Principal = CONTROL, db: Session = Depends(get_db)) -> AgentOut:
        agent = fn(db, get_agent(db, agent_id), actor_user_id=principal.user.id)
        if name in ("pause", "resume", "suspend", "archive"):
            audit(db, action=f"agent.{name}", actor_user_id=principal.user.id, target_type="agent", target_id=agent.id)
            record_event(db, f"agent.{name}d" if name.endswith("e") else f"agent.{name}ed", agent_id=agent.id,
                         actor_user_id=principal.user.id, payload={})
        db.commit()
        return agent_out(get_agent(db, agent_id))

    handler.__name__ = f"agent_{name}"
    return handler


for _name in ("start", "pause", "resume", "stop", "suspend", "archive"):
    router.add_api_route(A + f"/{_name}", _control(_name), methods=["POST"], response_model=AgentOut)


@router.get(A + "/open-job")
def open_job(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    from nemesis.scheduler import queue

    get_agent(db, agent_id)
    return {"job": _job(queue.open_job(db, agent_id))}


# --------------------------------------------------------------------------- clone & location


@router.post(A + "/clone", response_model=AgentOut, status_code=201)
def clone(agent_id: uuid.UUID, body: CloneRequest, principal: Principal = CONTROL, db: Session = Depends(get_db)) -> AgentOut:
    new = genesis.clone_agent(db, get_agent(db, agent_id), body, actor_user_id=principal.user.id)
    db.commit()
    return agent_out(get_agent(db, new.id))


@router.get(A + "/lineage")
def lineage(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    return genesis.clone_history(db, get_agent(db, agent_id))


@router.put(A + "/location")
def set_location(agent_id: uuid.UUID, body: LocationUpdate, principal: Principal = CONTROL,
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    mig = genesis.assign_location(db, get_agent(db, agent_id), body, actor_user_id=principal.user.id)
    db.commit()
    return {"migration_id": str(mig.id), "agent": agent_out(get_agent(db, agent_id)).model_dump(mode="json")}


@router.get(A + "/migrations")
def migrations(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    rows = db.scalars(select(AgentMigration).where(AgentMigration.agent_id == agent_id).order_by(AgentMigration.created_at))
    return [{"id": str(m.id), "from_world_id": str(m.from_world_id) if m.from_world_id else None,
             "from_dimension_id": str(m.from_dimension_id) if m.from_dimension_id else None,
             "to_world_id": str(m.to_world_id), "to_dimension_id": str(m.to_dimension_id), "reason": m.reason,
             "created_at": m.created_at.isoformat()} for m in rows]


@router.get("/worlds/{world_id}/agents", response_model=list[AgentOut])
def world_agents(world_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[AgentOut]:
    return [agent_out(a) for a in genesis.agents_in(db, world_id=world_id)]


@router.get("/dimensions/{dimension_id}/agents", response_model=list[AgentOut])
def dimension_agents(dimension_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[AgentOut]:
    return [agent_out(a) for a in genesis.agents_in(db, dimension_id=dimension_id)]


# --------------------------------------------------------------------------- communication


CHAT = Depends(require(Permission.AGENTS_CHAT))


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="Conversation", min_length=1, max_length=200)


class OwnerMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=4000)


def _conv(c: Any) -> dict[str, Any]:
    return {"id": str(c.id), "title": c.title, "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat()}


def _msg(m: Any) -> dict[str, Any]:
    return {"id": str(m.id), "role": m.role, "content": m.content, "status": m.status, "model_name": m.model_name,
            "input_tokens": m.input_tokens, "output_tokens": m.output_tokens, "latency_ms": m.latency_ms,
            "structured": m.structured, "created_at": m.created_at.isoformat() if m.created_at else None}


@router.get(A + "/conversations")
def conversations(agent_id: uuid.UUID, _: Principal = CHAT, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    return [_conv(c) for c in chat.list_conversations(db, agent_id)]


@router.post(A + "/conversations", status_code=201)
def new_conversation(agent_id: uuid.UUID, body: ConversationCreate, principal: Principal = CHAT,
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    conv = chat.create_conversation(db, _intelligent(db, agent_id), user_id=principal.user.id, title=body.title)
    db.commit()
    return _conv(conv)


@router.get(A + "/conversations/{conversation_id}/messages")
def conversation_messages(agent_id: uuid.UUID, conversation_id: uuid.UUID, _: Principal = CHAT,
                          db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    conv = chat.get_conversation(db, agent_id, conversation_id)
    return [_msg(m) for m in chat.messages(db, conv.id)]


@router.post(A + "/conversations/{conversation_id}/messages", status_code=201)
def post_message(agent_id: uuid.UUID, conversation_id: uuid.UUID, body: OwnerMessage, principal: Principal = CHAT,
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    """Synchronous: waits for the agent's model to answer (bounded by the
    provider timeout). Fails with ``no_ai_provider`` when the agent cannot reason."""
    agent = _intelligent(db, agent_id)
    conv = chat.get_conversation(db, agent_id, conversation_id)
    owner_msg, agent_msg = chat.send_owner_message(db, agent, conv, body.content, user_id=principal.user.id)
    db.commit()
    return {"owner_message": _msg(owner_msg), "agent_message": _msg(agent_msg)}


@router.get(A + "/messages")
def agent_messages(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    return [{"id": str(m.id), "sender_agent_id": str(m.sender_agent_id), "recipient_agent_id": str(m.recipient_agent_id),
             "thread_id": str(m.thread_id), "content": m.content, "status": m.status,
             "created_at": m.created_at.isoformat()} for m in messaging.list_for_agent(db, agent_id)]
