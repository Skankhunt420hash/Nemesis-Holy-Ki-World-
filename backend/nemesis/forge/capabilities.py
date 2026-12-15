"""Tool Forge capabilities for agents.

Agents can propose tool projects, develop them (model-generated code, tested
in the sandbox) and — only with the ``forge.register_internal`` permission —
register a validated *tool* (never a connector: external services need an
owner-verified live check). Agents only act on projects they lead.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import Field
from sqlalchemy.orm import Session

from nemesis.capabilities.broker import CapabilityFailure
from nemesis.capabilities.catalog import StaticPlugin
from nemesis.capabilities.runtime import CapabilityContext, CapabilityDefinition, NoInput, _In
from nemesis.core.database import session_scope
from nemesis.domain.enums import ForgeKind, ForgeStatus
from nemesis.forge import service
from nemesis.sandbox import docker

PROV = {"origin": "nemesis-core", "phase": "03"}


def _own_project(session: Session, ctx: CapabilityContext, project_id: uuid.UUID):
    p = service.get_project(session, project_id)
    if p.agent_id != ctx.agent_id:
        raise CapabilityFailure("This forge project belongs to another agent", code="permission_denied")
    return p


class CreateToolIn(_In):
    name: str = Field(min_length=3, max_length=80)
    objective: str = Field(min_length=10, max_length=2000)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    test_cases: list[dict[str, Any]] = Field(min_length=1, max_length=20)


def _create(session: Session, ctx: CapabilityContext, args: CreateToolIn) -> dict[str, Any]:
    try:
        p = service.create_project(session, kind=ForgeKind.TOOL.value, name=args.name, objective=args.objective,
                                   input_schema=args.input_schema, output_schema=args.output_schema,
                                   test_cases=args.test_cases, agent_id=ctx.agent_id, test_cases_author="agent")
    except Exception as exc:
        if hasattr(exc, "code"):
            raise CapabilityFailure(str(getattr(exc, "message", exc))[:300], code=getattr(exc, "code")) from exc
        raise
    return {"project_id": str(p.id), "slug": p.slug, "status": p.status,
            "note": "test cases were written by the agent; owner review is recommended before registration"}


class ProjectIn(_In):
    project_id: uuid.UUID


def _develop(ctx: CapabilityContext, args: ProjectIn) -> dict[str, Any]:
    with session_scope() as s:
        p = _own_project(s, ctx, args.project_id)
        if p.status in (ForgeStatus.REGISTERED.value, ForgeStatus.DISABLED.value):
            raise CapabilityFailure(f"Project is {p.status}", code="invalid_state")
    return service.develop(args.project_id, agent_id=ctx.agent_id, cancel=ctx.cancel)


def _register(session: Session, ctx: CapabilityContext, args: ProjectIn) -> dict[str, Any]:
    p = _own_project(session, ctx, args.project_id)
    if p.kind != ForgeKind.TOOL.value:
        raise CapabilityFailure("Agents cannot register connectors; the owner must verify them", code="permission_denied")
    row = service.register(session, p.id, actor_agent_id=ctx.agent_id)
    return {"capability": row.key, "version": row.version, "status": "registered"}


def _list(session: Session, ctx: CapabilityContext, _: NoInput) -> dict[str, Any]:
    return {"projects": [service.serialize(p) for p in service.list_projects(session, ctx.agent_id)][:30]}


def _sandbox() -> tuple[bool, str]:
    return docker.availability()


PLUGIN = StaticPlugin("nemesis.forge", "1.0", (
    CapabilityDefinition("forge.create_tool", "Propose a tool", "Create a Tool Forge project (name, objective, JSON "
                         "schemas, test cases). Code is NOT written yet.", "1.0", CreateToolIn, _create,
                         "forge.create_tool", {"type": "object"}, category="software_building",
                         agent_permissions=("forge.develop",), handler_ref=f"{__name__}._create", provenance=PROV),
    CapabilityDefinition("forge.develop", "Develop a tool", "Generate the implementation with the agent's coding "
                         "model, statically check it, run the test cases in the sandbox and repair (bounded).", "1.0",
                         ProjectIn, _develop, "forge.develop", {"type": "object"}, category="software_building",
                         agent_permissions=("forge.develop", "sandbox.execute"), handler_ref=f"{__name__}._develop",
                         isolated=True, requires_sandbox=True, timeout_seconds=3600, supports_cancellation=True,
                         availability_check=_sandbox, risk_level="medium", provenance=PROV,
                         resource_requirements={"model_calls": 4, "sandbox_runs": 3}),
    CapabilityDefinition("forge.register", "Register a validated tool", "Register a tool whose active version passed "
                         "all sandbox tests as capability tool.<slug>.", "1.0", ProjectIn, _register, "forge.register",
                         {"type": "object"}, category="software_building",
                         agent_permissions=("forge.register_internal",), handler_ref=f"{__name__}._register",
                         risk_level="medium", provenance=PROV),
    CapabilityDefinition("forge.list_own", "List own forge projects", "List the Tool Forge projects this agent leads.",
                         "1.0", NoInput, _list, "forge.list_own", {"type": "object"}, category="software_building",
                         agent_permissions=("forge.develop",), handler_ref=f"{__name__}._list", provenance=PROV),
))
