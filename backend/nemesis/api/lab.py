"""Genesis Laboratory API: Tool Forge / Connector Builder, Capability
Acquisition, Skill Library, Integrations, model routing and benchmarks.

Long operations (model code generation, technology hunts) run as capability
jobs in the scheduler worker; sandbox test runs of owner-supplied code are
short and run inline (bounded by the sandbox timeout).
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.acquisition import service as acquisition
from nemesis.agents.service import get_agent
from nemesis.api.engine import _download
from nemesis.audit.service import audit
from nemesis.brain import benchmark, routing
from nemesis.brain import service as brain_service
from nemesis.capabilities import jobs
from nemesis.core.database import get_db
from nemesis.core.errors import AppError, NotFoundError
from nemesis.domain.enums import ForgeKind, IntegrationKind, ModelTaskKind, SkillKind
from nemesis.domain.models import CapabilityRequest, ModelAssignment, ModelBenchmarkRun
from nemesis.forge import service as forge
from nemesis.integrations import service as integrations
from nemesis.skills import service as skills
from nemesis.security.deps import Principal, require
from nemesis.security.permissions import Permission

router = APIRouter(tags=["laboratory"])
READ = Depends(require(Permission.CAPABILITIES_READ))


# --------------------------------------------------------------------------- Tool Forge


class ForgeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: ForgeKind = ForgeKind.TOOL
    name: str = Field(min_length=3, max_length=80)
    objective: str = Field(min_length=10, max_length=4000)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    test_cases: list[dict[str, Any]] = Field(min_length=1, max_length=30)
    spec: dict[str, Any] = Field(default_factory=dict)
    agent_id: uuid.UUID | None = None
    acquisition_project_id: uuid.UUID | None = None


@router.get("/forge/projects")
def forge_list(agent_id: uuid.UUID | None = None, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return [forge.serialize(p) for p in forge.list_projects(db, agent_id)]


@router.post("/forge/projects", status_code=201)
def forge_create(body: ForgeCreate, principal: Principal = Depends(require(Permission.FORGE_WRITE)),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    p = forge.create_project(db, kind=body.kind.value, name=body.name, objective=body.objective,
                             input_schema=body.input_schema, output_schema=body.output_schema,
                             test_cases=body.test_cases, spec=body.spec, agent_id=body.agent_id,
                             actor_user_id=principal.user.id, acquisition_project_id=body.acquisition_project_id)
    if body.acquisition_project_id:
        acquisition.attach_forge(db, acquisition.get(db, body.acquisition_project_id), p.id,
                                 actor_user_id=principal.user.id)
    db.commit()
    return forge.serialize(p, detail=True)


@router.get("/forge/projects/{project_id}")
def forge_get(project_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    p = forge.get_project(db, project_id)
    return {**forge.serialize(p, detail=True),
            "versions": [forge.serialize_version(v) for v in forge.versions(db, project_id)]}


class OwnerCode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_code: str = Field(min_length=10, max_length=60_000)
    notes: str = Field(default="", max_length=2000)


@router.post("/forge/projects/{project_id}/versions", status_code=201)
def forge_add_version(project_id: uuid.UUID, body: OwnerCode, principal: Principal = Depends(require(Permission.FORGE_WRITE)),
                      db: Session = Depends(get_db)) -> dict[str, Any]:
    p = forge.get_project(db, project_id)
    v = forge.add_version(db, p, body.source_code, method="owner", generated_by=f"user:{principal.user.username}",
                          notes=body.notes, actor_user_id=principal.user.id)
    db.commit()
    return forge.serialize_version(v)


@router.post("/forge/projects/{project_id}/versions/{version}/test")
def forge_test(project_id: uuid.UUID, version: int, principal: Principal = Depends(require(Permission.FORGE_WRITE)),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    forge.get_version(db, project_id, version)
    db.commit()  # release the request transaction before the sandbox run
    result = forge.test_version(project_id, version, actor_user_id=principal.user.id)
    p = forge.get_project(db, project_id)
    if result.get("status") == "passed" and p.active_version is None:
        p.active_version = version
        db.commit()
    return result


@router.post("/forge/projects/{project_id}/develop", status_code=202)
def forge_develop(project_id: uuid.UUID, principal: Principal = Depends(require(Permission.FORGE_WRITE)),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    """Queue model-driven development by the project's lead agent (worker job)."""
    p = forge.get_project(db, project_id)
    if p.agent_id is None:
        raise AppError("Assign a lead agent to the project first (model development runs as that agent)",
                       code="no_agent")
    job = jobs.enqueue(db, p.agent_id, "forge.develop", {"project_id": str(p.id)}, actor_user_id=principal.user.id)
    db.commit()
    return {"job_id": str(job.id), "agent_id": str(p.agent_id)}


class VersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int | None = Field(default=None, ge=1)


@router.post("/forge/projects/{project_id}/register")
def forge_register(project_id: uuid.UUID, body: VersionIn, principal: Principal = Depends(require(Permission.FORGE_REGISTER)),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    row = forge.register(db, project_id, version=body.version, actor_user_id=principal.user.id)
    p = forge.get_project(db, project_id)
    if p.acquisition_project_id:
        acquisition.sync_from_forge(db, acquisition.get(db, p.acquisition_project_id))
    db.commit()
    return {"capability": row.key, "version": row.version, "project": forge.serialize(p)}


@router.post("/forge/projects/{project_id}/rollback")
def forge_rollback(project_id: uuid.UUID, body: VersionIn, principal: Principal = Depends(require(Permission.FORGE_REGISTER)),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.version is None:
        raise AppError("version is required", code="invalid_version")
    p = forge.rollback(db, project_id, body.version, actor_user_id=principal.user.id)
    db.commit()
    return forge.serialize(p)


@router.post("/forge/projects/{project_id}/disable")
def forge_disable(project_id: uuid.UUID, principal: Principal = Depends(require(Permission.FORGE_REGISTER)),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    p = forge.disable(db, project_id, actor_user_id=principal.user.id)
    db.commit()
    return forge.serialize(p)


class LiveCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.post("/forge/projects/{project_id}/verify-live")
def forge_verify_connector(project_id: uuid.UUID, body: LiveCheck,
                           principal: Principal = Depends(require(Permission.FORGE_REGISTER)),
                           db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run the connector's validated version against the REAL service once (owner-triggered)."""
    from nemesis.capabilities.runtime import CapabilityContext
    from nemesis.forge.runtime import _connector_call

    p = forge.get_project(db, project_id)
    if p.kind != ForgeKind.CONNECTOR.value:
        raise AppError("Only connectors need live verification", code="not_connector")
    if p.active_version is None:
        raise AppError("No version passed the offline tests yet", code="forge_not_validated")
    v = forge.get_version(db, project_id, p.active_version)
    spec, source = dict(p.spec), v.source_code
    db.commit()
    ctx = CapabilityContext(agent_id=p.agent_id or uuid.uuid4(), actor="owner", actor_user_id=principal.user.id)
    try:
        out = _connector_call(source, spec, body.arguments, ctx)
        import jsonschema

        jsonschema.validate(out, p.output_schema)
        result = {"ok": True, "output_preview": str(out)[:500]}
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {getattr(exc, 'message', exc)}"[:300]}
    p = forge.mark_live_verified(db, project_id, result, actor_user_id=principal.user.id)
    db.commit()
    return {**result, "project": forge.serialize(p)}


@router.get("/forge/projects/{project_id}/export")
def forge_export(project_id: uuid.UUID, principal: Principal = READ, db: Session = Depends(get_db)) -> Response:
    p = forge.get_project(db, project_id)
    data = forge.export_zip(db, project_id)
    audit(db, action="forge.export", actor_user_id=principal.user.id, target_type="forge_project", target_id=p.id)
    db.commit()
    return _download(data, f"forge-{p.slug}.zip", "application/zip")


# --------------------------------------------------------------------------- acquisition


@router.get("/acquisitions")
def acq_list(status: str | None = None, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return [acquisition.serialize(p) for p in acquisition.list_projects(db, status)]


@router.get("/acquisitions/{project_id}")
def acq_get(project_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    p = acquisition.get(db, project_id)
    acquisition.sync_from_forge(db, p)
    db.commit()
    return acquisition.serialize(p, detail=True)


class AcqCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capability_name: str = Field(min_length=3, max_length=120)
    description: str = Field(default="", max_length=4000)
    lead_agent_id: uuid.UUID | None = None
    capability_request_id: uuid.UUID | None = None


@router.post("/acquisitions", status_code=201)
def acq_create(body: AcqCreate, principal: Principal = Depends(require(Permission.ACQUISITION_WRITE)),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.capability_request_id:
        req = db.get(CapabilityRequest, body.capability_request_id)
        if req is None:
            raise NotFoundError("Capability request not found")
        p = acquisition.from_request(db, req, actor_user_id=principal.user.id)
        created = True
    else:
        p, created = acquisition.create_or_attach(db, body.capability_name, description=body.description,
                                                  agent_id=body.lead_agent_id, actor_user_id=principal.user.id)
    db.commit()
    return {**acquisition.serialize(p, detail=True), "created": created}


class AcqTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(min_length=3, max_length=32)
    note: str = Field(default="", max_length=1000)


@router.post("/acquisitions/{project_id}/transition")
def acq_transition(project_id: uuid.UUID, body: AcqTransition,
                   principal: Principal = Depends(require(Permission.ACQUISITION_WRITE)),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    p = acquisition.transition(db, acquisition.get(db, project_id), body.status, note=body.note,
                               actor_user_id=principal.user.id)
    db.commit()
    return acquisition.serialize(p, detail=True)


class AcqAgent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: uuid.UUID | None = None


@router.post("/acquisitions/{project_id}/research", status_code=202)
def acq_research(project_id: uuid.UUID, body: AcqAgent, principal: Principal = Depends(require(Permission.ACQUISITION_WRITE)),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    p = acquisition.get(db, project_id)
    agent_id = body.agent_id or p.lead_agent_id
    if agent_id is None:
        raise AppError("Choose an agent to run the research", code="no_agent")
    task = acquisition.start_research(db, p, agent_id=agent_id, actor_user_id=principal.user.id)
    job = jobs.enqueue(db, agent_id, "web.research",
                       {"objective": task.objective[:2000], "research_task_id": str(task.id),
                        "acquisition_project_id": str(p.id)}, actor_user_id=principal.user.id)
    task.job_id = job.id
    db.commit()
    return {"research_task_id": str(task.id), "job_id": str(job.id)}


@router.post("/acquisitions/{project_id}/hunt", status_code=202)
def acq_hunt(project_id: uuid.UUID, body: AcqAgent, principal: Principal = Depends(require(Permission.ACQUISITION_WRITE)),
             db: Session = Depends(get_db)) -> dict[str, Any]:
    p = acquisition.get(db, project_id)
    agent_id = body.agent_id or p.lead_agent_id
    if agent_id is None:
        raise AppError("Choose an agent to run the Technology Hunter", code="no_agent")
    job = jobs.enqueue(db, agent_id, "acquisition.hunt_technology", {"acquisition_project_id": str(p.id)},
                       actor_user_id=principal.user.id)
    db.commit()
    return {"job_id": str(job.id), "agent_id": str(agent_id)}


class AcqEvaluate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(min_length=3, max_length=2000)
    useful: bool


@router.post("/acquisitions/{project_id}/evaluate")
def acq_evaluate(project_id: uuid.UUID, body: AcqEvaluate,
                 principal: Principal = Depends(require(Permission.ACQUISITION_WRITE)),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    p = acquisition.evaluate(db, acquisition.get(db, project_id), body.model_dump(), actor_user_id=principal.user.id)
    db.commit()
    return acquisition.serialize(p, detail=True)


# --------------------------------------------------------------------------- skills


class SkillCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=80)
    kind: SkillKind = SkillKind.INSTRUCTION
    description: str = Field(default="", max_length=4000)
    instructions: str = Field(default="", max_length=40_000)
    required_capabilities: list[str] = Field(default_factory=list, max_length=30)
    workflow: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    resource_requirements: dict[str, Any] = Field(default_factory=dict)
    license: str = Field(default="", max_length=120)


class SkillVersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instructions: str = Field(default="", max_length=40_000)
    required_capabilities: list[str] = Field(default_factory=list, max_length=30)
    workflow: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    resource_requirements: dict[str, Any] = Field(default_factory=dict)
    change_note: str = Field(min_length=3, max_length=500)


@router.get("/skills")
def skill_list(_: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return [skills.serialize(s) for s in skills.list_skills(db)]


@router.post("/skills", status_code=201)
def skill_create(body: SkillCreate, principal: Principal = Depends(require(Permission.SKILLS_WRITE)),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.create(db, name=body.name, kind=body.kind.value, description=body.description,
                      instructions=body.instructions, required_capabilities=body.required_capabilities,
                      workflow=body.workflow, resource_requirements=body.resource_requirements,
                      author=principal.user.username, license=body.license, trust="owner",
                      actor_user_id=principal.user.id)
    db.commit()
    return skills.serialize(s, db, detail=True)


@router.get("/skills/{skill_id}")
def skill_get(skill_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> dict[str, Any]:
    return skills.serialize(skills.get(db, skill_id), db, detail=True)


@router.post("/skills/{skill_id}/versions", status_code=201)
def skill_version(skill_id: uuid.UUID, body: SkillVersionIn, principal: Principal = Depends(require(Permission.SKILLS_WRITE)),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.get(db, skill_id)
    skills.add_version(db, s, **body.model_dump(), actor_user_id=principal.user.id)
    db.commit()
    return skills.serialize(s, db, detail=True)


@router.post("/skills/{skill_id}/validate")
def skill_validate(skill_id: uuid.UUID, principal: Principal = Depends(require(Permission.SKILLS_WRITE)),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.get(db, skill_id)
    result = skills.validate(db, s, actor_user_id=principal.user.id)
    db.commit()
    return {**result, "skill": skills.serialize(s)}


class SkillTrust(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trust: str = Field(pattern=r"^(untrusted|reviewed|owner)$")


@router.post("/skills/{skill_id}/trust")
def skill_trust(skill_id: uuid.UUID, body: SkillTrust, principal: Principal = Depends(require(Permission.SKILLS_TRUST)),
                db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.set_trust(db, skills.get(db, skill_id), body.trust, actor_user_id=principal.user.id)
    db.commit()
    return skills.serialize(s)


class SkillStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(pattern=r"^(draft|disabled)$")


@router.post("/skills/{skill_id}/status")
def skill_status(skill_id: uuid.UUID, body: SkillStatus, principal: Principal = Depends(require(Permission.SKILLS_WRITE)),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.set_status(db, skills.get(db, skill_id), body.status, actor_user_id=principal.user.id)
    db.commit()
    return skills.serialize(s)


class SkillRollback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


@router.post("/skills/{skill_id}/rollback")
def skill_rollback(skill_id: uuid.UUID, body: SkillRollback, principal: Principal = Depends(require(Permission.SKILLS_WRITE)),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.rollback(db, skills.get(db, skill_id), body.version, actor_user_id=principal.user.id)
    db.commit()
    return skills.serialize(s, db, detail=True)


class SkillAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: uuid.UUID
    pinned_version: int | None = Field(default=None, ge=1)


@router.post("/skills/{skill_id}/assign")
def skill_assign(skill_id: uuid.UUID, body: SkillAssign, principal: Principal = Depends(require(Permission.SKILLS_WRITE)),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.get(db, skill_id)
    skills.assign(db, s, body.agent_id, pinned_version=body.pinned_version, actor_user_id=principal.user.id)
    db.commit()
    return skills.serialize(s, db, detail=True)


@router.delete("/skills/{skill_id}/assign/{agent_id}")
def skill_unassign(skill_id: uuid.UUID, agent_id: uuid.UUID, principal: Principal = Depends(require(Permission.SKILLS_WRITE)),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.get(db, skill_id)
    skills.unassign(db, s, agent_id, actor_user_id=principal.user.id)
    db.commit()
    return skills.serialize(s, db, detail=True)


@router.get("/agents/{agent_id}/skills")
def agent_skills(agent_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    get_agent(db, agent_id)
    return [{**skills.serialize(s), "pinned_version": a.pinned_version, "agent_usage_count": a.usage_count}
            for a, s in skills.assigned(db, agent_id)]


class SkillImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skill_md: str = Field(min_length=10, max_length=60_000)
    source: str = Field(default="", max_length=500)


@router.post("/skills/import", status_code=201)
def skill_import(body: SkillImport, principal: Principal = Depends(require(Permission.SKILLS_WRITE)),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    s = skills.import_skill_md(db, body.skill_md, source=body.source, actor_user_id=principal.user.id)
    db.commit()
    return skills.serialize(s, db, detail=True)


@router.get("/skills/{skill_id}/export")
def skill_export(skill_id: uuid.UUID, _: Principal = READ, db: Session = Depends(get_db)) -> Response:
    s = skills.get(db, skill_id)
    return _download(skills.export_skill_md(db, s).encode(), f"{s.slug}-SKILL.md", "text/markdown")


# --------------------------------------------------------------------------- integrations


class IntegrationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: IntegrationKind
    name: str = Field(min_length=2, max_length=80)
    base_url: str = Field(min_length=8, max_length=500)
    api_key_env: str | None = Field(default=None, max_length=120)
    config: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=30.0, ge=1, le=600)


class IntegrationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=80)
    base_url: str | None = Field(default=None, min_length=8, max_length=500)
    api_key_env: str | None = Field(default=None, max_length=120)
    config: dict[str, Any] | None = None
    timeout_seconds: float | None = Field(default=None, ge=1, le=600)
    enabled: bool | None = None


@router.get("/integrations")
def int_list(_: Principal = Depends(require(Permission.INTEGRATIONS_READ)), db: Session = Depends(get_db)) -> dict[str, Any]:
    from nemesis.domain.models import Integration

    rows = db.scalars(select(Integration).order_by(Integration.kind, Integration.name))
    return {"integrations": [integrations.serialize(r) for r in rows], "matrix": integrations.status_matrix(db)}


@router.post("/integrations", status_code=201)
def int_create(body: IntegrationIn, principal: Principal = Depends(require(Permission.INTEGRATIONS_WRITE)),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    row = integrations.create(db, body.model_dump(mode="json"), actor_user_id=principal.user.id)
    db.commit()
    return integrations.serialize(row)


@router.patch("/integrations/{integration_id}")
def int_update(integration_id: uuid.UUID, body: IntegrationUpdate,
               principal: Principal = Depends(require(Permission.INTEGRATIONS_WRITE)),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    row = integrations.update(db, integrations.get(db, integration_id), body.model_dump(mode="json", exclude_unset=True),
                              actor_user_id=principal.user.id)
    db.commit()
    return integrations.serialize(row)


@router.post("/integrations/{integration_id}/test")
def int_test(integration_id: uuid.UUID, principal: Principal = Depends(require(Permission.INTEGRATIONS_WRITE)),
             db: Session = Depends(get_db)) -> dict[str, Any]:
    row = integrations.get(db, integration_id)
    result = integrations.test_connection(db, row, actor_user_id=principal.user.id)
    db.commit()
    return {**result, "integration": integrations.serialize(row)}


@router.delete("/integrations/{integration_id}", status_code=204)
def int_delete(integration_id: uuid.UUID, principal: Principal = Depends(require(Permission.INTEGRATIONS_WRITE)),
               db: Session = Depends(get_db)) -> Response:
    integrations.delete(db, integrations.get(db, integration_id), actor_user_id=principal.user.id)
    db.commit()
    return Response(status_code=204)


# --------------------------------------------------------------------------- model routing & benchmarks


class RouteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_kind: ModelTaskKind
    provider_id: uuid.UUID
    model: str = Field(min_length=1, max_length=200)
    agent_id: uuid.UUID | None = None
    priority: int = Field(default=0, ge=-100, le=100)
    enabled: bool = True
    allow_fallback: bool = True


@router.get("/model-routes")
def routes_list(agent_id: uuid.UUID | None = None, _: Principal = Depends(require(Permission.PROVIDERS_READ)),
                db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(ModelAssignment).order_by(ModelAssignment.task_kind, ModelAssignment.priority.desc())
    rows = [routing.serialize(a) for a in db.scalars(stmt)
            if agent_id is None or a.agent_id in (None, agent_id)]
    out: dict[str, Any] = {"routes": rows, "task_kinds": [k.value for k in ModelTaskKind]}
    if agent_id:
        out["explain"] = routing.explain_routes(db, get_agent(db, agent_id))
    return out


@router.post("/model-routes", status_code=201)
def routes_create(body: RouteIn, principal: Principal = Depends(require(Permission.PROVIDERS_WRITE)),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    a = routing.create_assignment(db, body.model_dump(), actor_user_id=principal.user.id)
    db.commit()
    return routing.serialize(a)


@router.delete("/model-routes/{assignment_id}", status_code=204)
def routes_delete(assignment_id: uuid.UUID, principal: Principal = Depends(require(Permission.PROVIDERS_WRITE)),
                  db: Session = Depends(get_db)) -> Response:
    routing.delete_assignment(db, assignment_id, actor_user_id=principal.user.id)
    db.commit()
    return Response(status_code=204)


class BenchmarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: uuid.UUID
    model: str | None = Field(default=None, max_length=200)


@router.get("/model-benchmarks")
def bench_list(limit: int = Query(20, ge=1, le=100), _: Principal = Depends(require(Permission.PROVIDERS_READ)),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.scalars(select(ModelBenchmarkRun).order_by(ModelBenchmarkRun.created_at.desc()).limit(limit))
    return {"suite": benchmark.SUITE_VERSION, "cases": [{"id": c.id, "dimension": c.dimension} for c in benchmark.CASES],
            "runs": [benchmark.serialize(r) for r in rows]}


@router.post("/model-benchmarks", status_code=202)
def bench_start(body: BenchmarkIn, principal: Principal = Depends(require(Permission.PROVIDERS_WRITE)),
                db: Session = Depends(get_db)) -> dict[str, Any]:
    provider = brain_service.get_provider(db, body.provider_id)
    model = body.model or provider.default_model
    if not model:
        raise AppError("Choose a model (the provider has no default model)", code="no_model")
    run = benchmark.start(db, provider, model, actor_user_id=principal.user.id)
    db.commit()
    benchmark.run_in_background(run.id)
    return benchmark.serialize(run)
