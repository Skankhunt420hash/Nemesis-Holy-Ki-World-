"""Universal Capability Engine API: catalogue, executions, owner runs,
autonomy policies, authorizations, artifacts, workspaces, research, sandbox.

Routes commit; services never commit. All state changes are audited in the
service layer (same transaction).
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.agents.service import get_agent
from nemesis.artifacts import service as artifacts
from nemesis.audit.service import audit
from nemesis.capabilities import authorizations, broker, catalog, jobs, policies
from nemesis.core.database import get_db
from nemesis.core.errors import NotFoundError
from nemesis.domain.enums import ArtifactKind, GoalCategory
from nemesis.domain.models import AutonomyPolicy, CapabilityExecution, ResearchTask
from nemesis.research import engine as research
from nemesis.research import search
from nemesis.sandbox import capabilities as sandbox_caps
from nemesis.sandbox import workspaces as wsvc
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission

router = APIRouter(tags=["capability-engine"])
READ = Depends(require(Permission.CAPABILITIES_READ))
RUN = Depends(require(Permission.CAPABILITIES_RUN))


def _sanitize_filename(name: str) -> str:
    return artifacts.sanitize_filename(name).replace('"', "")


def _download(data: bytes, name: str, mime: str = "application/octet-stream") -> Response:
    return Response(content=data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{_sanitize_filename(name)}"',
                             "X-Content-Type-Options": "nosniff",
                             "Content-Security-Policy": "default-src 'none'; sandbox"})


# --------------------------------------------------------------------------- catalogue


@router.get("/capabilities")
def list_capabilities(category: str | None = None, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = catalog.list_records(db, category)
    db.commit()
    return {"plugins": catalog.load_plugins(), "categories": sorted({r.category for r in rows} | set(catalog.CATEGORIES)),
            "capabilities": [catalog.serialize_record(r) for r in rows]}


@router.get("/capabilities/{key}")
def get_capability(key: str, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    catalog.sync_catalog(db)
    row = catalog.record_for(db, key)
    if row is None:
        raise NotFoundError("Capability not found")
    db.commit()
    return catalog.serialize_record(row)


class SuspendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suspended: bool


@router.post("/capabilities/{key}/suspend")
def suspend_capability(key: str, body: SuspendIn, principal: Principal = Depends(require(Permission.CAPABILITIES_MANAGE)),
                       db: Session = Depends(get_db)) -> dict[str, Any]:
    row = catalog.set_suspended(db, key, body.suspended, actor_user_id=principal.user.id)
    db.commit()
    return catalog.serialize_record(row)


@router.get("/agents/{agent_id}/capability-status")
def agent_capability_status(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    view = catalog.agent_view(db, get_agent(db, agent_id))
    db.commit()
    return view


# --------------------------------------------------------------------------- executions & owner runs


@router.get("/capability-executions")
def list_executions(agent_id: uuid.UUID | None = None, capability: str | None = None, status: str | None = None,
                    limit: int = Query(50, ge=1, le=200), _: Principal = READ,
                    db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    stmt = select(CapabilityExecution).order_by(CapabilityExecution.created_at.desc()).limit(limit)
    if agent_id:
        stmt = stmt.where(CapabilityExecution.agent_id == agent_id)
    if capability:
        stmt = stmt.where(CapabilityExecution.capability_key == capability)
    if status:
        stmt = stmt.where(CapabilityExecution.status == status)
    return [broker.serialize_execution(e) for e in db.scalars(stmt)]


@router.get("/capability-executions/{execution_id}")
def get_execution(execution_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    ex = db.get(CapabilityExecution, execution_id)
    if ex is None:
        raise NotFoundError("Execution not found")
    return broker.serialize_execution(ex)


@router.post("/capability-executions/{execution_id}/cancel")
def cancel_execution(execution_id: uuid.UUID, principal: Principal = RUN, db: Session = Depends(get_db)) -> dict[str, Any]:
    ex = broker.request_cancel(db, execution_id, actor_user_id=principal.user.id)
    db.commit()
    return broker.serialize_execution(ex)


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capability: str = Field(min_length=3, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.post("/agents/{agent_id}/capability-runs", status_code=202)
def start_run(agent_id: uuid.UUID, body: RunIn, principal: Principal = RUN, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Queue a capability run on the agent's behalf; a scheduler worker executes it."""
    job = jobs.enqueue(db, agent_id, body.capability, body.arguments, actor_user_id=principal.user.id)
    audit(db, action="capability.run_queued", actor_user_id=principal.user.id, target_type="agent", target_id=agent_id,
          details={"capability": body.capability, "job_id": str(job.id)})
    db.commit()
    return {"job_id": str(job.id), "status": job.status, "capability": body.capability}


# --------------------------------------------------------------------------- autonomy policies


class PolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=80)
    description: str = Field(default="", max_length=1000)
    allowed_permissions: list[str] = Field(default_factory=list, max_length=30)
    denied_capabilities: list[str] = Field(default_factory=list, max_length=100)
    auto_activate_goal_categories: list[GoalCategory] = Field(default_factory=list)
    max_executions_per_day: int = Field(default=200, ge=0, le=100_000)
    max_research_runs_per_day: int = Field(default=5, ge=0, le=1000)
    max_sandbox_seconds_per_day: int = Field(default=900, ge=0, le=86_400)


class PolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str | None = Field(default=None, max_length=1000)
    allowed_permissions: list[str] | None = Field(default=None, max_length=30)
    denied_capabilities: list[str] | None = Field(default=None, max_length=100)
    auto_activate_goal_categories: list[GoalCategory] | None = None
    max_executions_per_day: int | None = Field(default=None, ge=0, le=100_000)
    max_research_runs_per_day: int | None = Field(default=None, ge=0, le=1000)
    max_sandbox_seconds_per_day: int | None = Field(default=None, ge=0, le=86_400)


@router.get("/autonomy-policies")
def list_policies(_: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    policies.ensure_builtin(db)
    db.commit()
    rows = db.scalars(select(AutonomyPolicy).order_by(AutonomyPolicy.is_builtin.desc(), AutonomyPolicy.name))
    return {"policies": [policies.serialize(p) for p in rows],
            "agent_permissions": policies.AGENT_PERMISSIONS, "restricted_scopes": policies.RESTRICTED_SCOPES}


@router.post("/autonomy-policies", status_code=201)
def create_policy(body: PolicyIn, principal: Principal = Depends(require(Permission.POLICIES_WRITE)),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    p = policies.create_policy(db, body.model_dump(mode="json"), actor_user_id=principal.user.id)
    db.commit()
    return policies.serialize(p)


@router.patch("/autonomy-policies/{policy_id}")
def update_policy(policy_id: uuid.UUID, body: PolicyUpdate, principal: Principal = Depends(require(Permission.POLICIES_WRITE)),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    p = policies.update_policy(db, policies.get_policy(db, policy_id), body.model_dump(mode="json", exclude_none=True),
                               actor_user_id=principal.user.id)
    db.commit()
    return policies.serialize(p)


class AssignPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_id: uuid.UUID | None


@router.put("/agents/{agent_id}/autonomy-policy")
def assign_policy(agent_id: uuid.UUID, body: AssignPolicy, principal: Principal = Depends(require(Permission.POLICIES_WRITE)),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    agent = get_agent(db, agent_id)
    policies.assign(db, agent, body.policy_id, actor_user_id=principal.user.id)
    db.commit()
    p = policies.policy_for(db, agent)
    return {"agent_id": str(agent.id), "policy": policies.serialize(p) if p else None}


@router.get("/agents/{agent_id}/autonomy-policy")
def get_agent_policy(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    agent = get_agent(db, agent_id)
    p = policies.policy_for(db, agent)
    return {"agent_id": str(agent.id), "policy": policies.serialize(p) if p else None}


# --------------------------------------------------------------------------- authorizations


@router.get("/authorizations")
def list_authorizations(status: str | None = None, agent_id: uuid.UUID | None = None, _: Principal = READ,
                        db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return [authorizations.serialize(r) for r in authorizations.list_requests(db, status, agent_id)]


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool
    note: str = Field(default="", max_length=2000)
    execute: bool = True  # approved requests are queued for execution immediately


@router.post("/authorizations/{request_id}/decision")
def decide_authorization(request_id: uuid.UUID, body: DecisionIn,
                         principal: Principal = Depends(require(Permission.AUTHORIZATIONS_DECIDE)),
                         db: Session = Depends(get_db)) -> dict[str, Any]:
    r = authorizations.decide(db, authorizations.get(db, request_id), body.approve, body.note,
                              actor_user_id=principal.user.id)
    job_id = None
    if body.approve and body.execute:
        job = jobs.enqueue(db, r.agent_id, r.capability_key, r.arguments, actor_user_id=principal.user.id,
                           authorization_id=r.id)
        job_id = str(job.id)
    db.commit()
    return {**authorizations.serialize(r), "job_id": job_id}


# --------------------------------------------------------------------------- artifacts


@router.get("/artifacts")
def list_artifacts(agent_id: uuid.UUID | None = None, kind: ArtifactKind | None = None, project_id: str | None = None,
                   limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                   _: Principal = Depends(require(Permission.ARTIFACTS_READ)), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows, total = artifacts.list_artifacts(db, agent_id=agent_id, kind=kind.value if kind else None,
                                           project_id=project_id, limit=limit, offset=offset)
    return {"total": total, "items": [artifacts.serialize(a) for a in rows],
            "usage_bytes": artifacts.usage_bytes(db, agent_id) if agent_id else artifacts.usage_bytes(db)}


@router.get("/artifacts/{artifact_id}")
def get_artifact(artifact_id: uuid.UUID, _: Principal = Depends(require(Permission.ARTIFACTS_READ)),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    a = artifacts.get(db, artifact_id)
    out = artifacts.serialize(a)
    if artifacts.is_text(a) and a.size_bytes <= 400_000:
        out["text"] = artifacts.read_bytes(a).decode("utf-8", errors="replace")
    return out


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: uuid.UUID, _: Principal = Depends(require(Permission.ARTIFACTS_READ)),
                      db: Session = Depends(get_db)) -> Response:
    a = artifacts.get(db, artifact_id)
    return _download(artifacts.read_bytes(a), a.name)


class ExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


@router.post("/artifacts/export")
def export_artifacts(body: ExportIn, principal: Principal = Depends(require(Permission.ARTIFACTS_READ)),
                     db: Session = Depends(get_db)) -> Response:
    rows = [artifacts.get(db, i) for i in body.artifact_ids]
    data = artifacts.export_bundle(db, rows)
    audit(db, action="artifact.export", actor_user_id=principal.user.id, target_type="artifact",
          details={"count": len(rows)})
    db.commit()
    return _download(data, "nemesis-artifacts.zip", "application/zip")


class AccessIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    access: str = Field(pattern=r"^(private|shared)$")


@router.post("/artifacts/{artifact_id}/access")
def set_artifact_access(artifact_id: uuid.UUID, body: AccessIn,
                        principal: Principal = Depends(require(Permission.ARTIFACTS_MANAGE)),
                        db: Session = Depends(get_db)) -> dict[str, Any]:
    a = artifacts.get(db, artifact_id)
    artifacts.set_access(db, a, body.access, actor_user_id=principal.user.id)
    db.commit()
    return artifacts.serialize(a)


@router.delete("/artifacts/{artifact_id}", status_code=204)
def delete_artifact(artifact_id: uuid.UUID, principal: Principal = Depends(require(Permission.ARTIFACTS_MANAGE)),
                    db: Session = Depends(get_db)) -> Response:
    artifacts.delete(db, artifacts.get(db, artifact_id), actor_user_id=principal.user.id)
    db.commit()
    return Response(status_code=204)


# --------------------------------------------------------------------------- workspaces


@router.get("/agents/{agent_id}/workspaces")
def list_workspaces(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    return [wsvc.serialize(w) for w in wsvc.list_for_agent(db, agent_id)]


class WorkspaceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)


@router.post("/agents/{agent_id}/workspaces", status_code=201)
def create_workspace(agent_id: uuid.UUID, body: WorkspaceIn, principal: Principal = Depends(require(Permission.WORKSPACES_WRITE)),
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    get_agent(db, agent_id)
    ws = wsvc.get_or_create(db, agent_id, body.name, actor_user_id=principal.user.id)
    db.commit()
    return wsvc.serialize(ws)


@router.get("/agents/{agent_id}/workspaces/{workspace_id}/files")
def workspace_files(agent_id: uuid.UUID, workspace_id: uuid.UUID, path: str = "", _: Principal = READ,
                    db: Session = Depends(get_db)) -> dict[str, Any]:
    ws = wsvc.get_for_agent(db, agent_id, workspace_id=workspace_id)
    return {"workspace": wsvc.serialize(ws), "path": path, "files": wsvc.list_files(ws, path)}


@router.get("/agents/{agent_id}/workspaces/{workspace_id}/file")
def workspace_file(agent_id: uuid.UUID, workspace_id: uuid.UUID, path: str, _: Principal = READ,
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    ws = wsvc.get_for_agent(db, agent_id, workspace_id=workspace_id)
    return wsvc.read_file(ws, path)


class FileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=400)
    content: str = Field(max_length=1_000_000)


@router.put("/agents/{agent_id}/workspaces/{workspace_id}/file")
def write_workspace_file(agent_id: uuid.UUID, workspace_id: uuid.UUID, body: FileIn,
                         principal: Principal = Depends(require(Permission.WORKSPACES_WRITE)),
                         db: Session = Depends(get_db)) -> dict[str, Any]:
    ws = wsvc.get_for_agent(db, agent_id, workspace_id=workspace_id)
    out = wsvc.write_file(db, ws, body.path, body.content)
    audit(db, action="workspace.owner_write", actor_user_id=principal.user.id, target_type="workspace",
          target_id=ws.id, details={"path": body.path[:200]})
    db.commit()
    return out


@router.get("/agents/{agent_id}/workspaces/{workspace_id}/export")
def export_workspace(agent_id: uuid.UUID, workspace_id: uuid.UUID, principal: Principal = READ,
                     db: Session = Depends(get_db)) -> Response:
    ws = wsvc.get_for_agent(db, agent_id, workspace_id=workspace_id)
    data = wsvc.export_zip(ws)
    audit(db, action="workspace.export", actor_user_id=principal.user.id, target_type="workspace", target_id=ws.id)
    db.commit()
    return _download(data, f"{ws.slug}.zip", "application/zip")


# --------------------------------------------------------------------------- research & sandbox


@router.get("/research")
def list_research(agent_id: uuid.UUID | None = None, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    stmt = select(ResearchTask).order_by(ResearchTask.created_at.desc()).limit(100)
    if agent_id:
        stmt = stmt.where(ResearchTask.agent_id == agent_id)
    return [{k: v for k, v in research.serialize(t).items() if k not in ("sources", "steps", "plan")}
            | {"source_count": len(t.sources)} for t in db.scalars(stmt)]


@router.get("/research/{task_id}")
def get_research(task_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    t = db.get(ResearchTask, task_id)
    if t is None:
        raise NotFoundError("Research task not found")
    return research.serialize(t)


class ResearchStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    objective: str = Field(min_length=10, max_length=2000)


@router.post("/agents/{agent_id}/research", status_code=202)
def start_research(agent_id: uuid.UUID, body: ResearchStart, principal: Principal = RUN,
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    agent = get_agent(db, agent_id)
    task = research.create_task(db, agent.id, body.objective, agent.performance_mode, requested_by_user_id=principal.user.id)
    job = jobs.enqueue(db, agent.id, "web.research", {"objective": body.objective, "research_task_id": str(task.id)},
                       actor_user_id=principal.user.id)
    task.job_id = job.id
    db.commit()
    return {"research_task_id": str(task.id), "job_id": str(job.id)}


@router.get("/system/capability-engine")
def engine_status(_: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    from nemesis.core.config import get_settings
    from nemesis.integrations import service as integrations

    s = get_settings()
    return {
        "sandbox": sandbox_caps.sandbox_status(),
        "web_research": {"enabled": s.web_research_enabled, "providers": search.enabled_providers(),
                         "configured_providers": s.research_providers},
        "integrations": integrations.status_matrix(db),
        "plugins": catalog.load_plugins(),
        "limits": {"workspace_quota_mb": s.workspace_quota_mb, "artifact_quota_mb_per_agent": s.artifact_quota_mb_per_agent,
                   "sandbox_cpus": s.sandbox_cpus, "sandbox_memory_mb": s.sandbox_memory_mb,
                   "sandbox_max_timeout_seconds": s.sandbox_max_timeout_seconds},
    }
