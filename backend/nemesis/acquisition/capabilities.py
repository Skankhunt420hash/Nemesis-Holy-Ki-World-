"""Capability-acquisition capabilities for agents."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import Field
from sqlalchemy.orm import Session

from nemesis.acquisition import service
from nemesis.capabilities.broker import CapabilityFailure
from nemesis.capabilities.catalog import StaticPlugin
from nemesis.capabilities.runtime import CapabilityContext, CapabilityDefinition, NoInput, _In
from nemesis.core.config import get_settings
from nemesis.research import search

PROV = {"origin": "nemesis-core", "phase": "03"}


class HuntIn(_In):
    acquisition_project_id: uuid.UUID


def _hunt(ctx: CapabilityContext, args: HuntIn) -> dict[str, Any]:
    from nemesis.core.database import session_scope

    with session_scope() as s:
        p = service.get(s, args.acquisition_project_id)
        involved = {str(p.lead_agent_id), *p.collaborator_agent_ids}
        if str(ctx.agent_id) not in involved and ctx.actor != "owner":
            raise CapabilityFailure("This agent is not part of the acquisition project", code="permission_denied")
    return service.hunt(ctx, args.acquisition_project_id)


def _hunt_available() -> tuple[bool, str]:
    if not get_settings().web_research_enabled:
        return False, "web research is disabled (NEMESIS_WEB_RESEARCH_ENABLED=false)"
    if not search.enabled_providers():
        return False, "no search provider is enabled"
    return True, ""


def _list(session: Session, ctx: CapabilityContext, _: NoInput) -> dict[str, Any]:
    rows = [p for p in service.list_projects(session)
            if p.lead_agent_id == ctx.agent_id or str(ctx.agent_id) in p.collaborator_agent_ids]
    return {"projects": [service.serialize(p) for p in rows[:20]]}


class StartIn(_In):
    capability_name: str = Field(min_length=3, max_length=120)
    description: str = Field(default="", max_length=2000)


def _start(session: Session, ctx: CapabilityContext, args: StartIn) -> dict[str, Any]:
    p, created = service.create_or_attach(session, args.capability_name, description=args.description,
                                          agent_id=ctx.agent_id)
    return {"project_id": str(p.id), "created": created, "status": p.status,
            "note": "joined the existing open project for this requirement" if not created else "project created"}


PLUGIN = StaticPlugin("nemesis.acquisition", "1.0", (
    CapabilityDefinition("acquisition.start", "Start capability acquisition", "Open (or join the existing) "
                         "acquisition project for a missing capability. Duplicates are merged.", "1.0", StartIn,
                         _start, "acquisition.start", {"type": "object"}, category="technology_acquisition",
                         agent_permissions=("acquisition.manage",), handler_ref=f"{__name__}._start", provenance=PROV),
    CapabilityDefinition("acquisition.hunt_technology", "Technology Hunter", "Search real registries for candidate "
                         "technologies and write a cited integration proposal (stored as an artifact).", "1.0", HuntIn,
                         _hunt, "acquisition.hunt_technology", {"type": "object"}, category="technology_acquisition",
                         agent_permissions=("acquisition.manage", "web.read_public"), isolated=True,
                         requires_network=True, timeout_seconds=600, supports_cancellation=True,
                         availability_check=_hunt_available, handler_ref=f"{__name__}._hunt", risk_level="medium",
                         provenance=PROV),
    CapabilityDefinition("acquisition.list_own", "List own acquisitions", "List acquisition projects this agent leads "
                         "or collaborates on.", "1.0", NoInput, _list, "acquisition.list_own", {"type": "object"},
                         category="technology_acquisition", agent_permissions=("acquisition.manage",),
                         handler_ref=f"{__name__}._list", provenance=PROV),
))
