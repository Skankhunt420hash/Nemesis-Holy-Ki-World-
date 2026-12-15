"""Universal capability catalogue and typed plugin interface.

Capabilities come from three sources:

* built-in code (``nemesis.capabilities.runtime``),
* capability plugins — modules exposing ``PLUGIN: CapabilityPlugin`` whose
  ``definitions()`` return ``CapabilityDefinition`` objects (any category and
  adapter: categories are an open vocabulary, not a closed enum),
* Tool Forge registrations (stored only in ``capability_definitions``; the
  executable definition is rebuilt from the validated, registered version).

``sync_catalog`` persists the metadata of every code-defined capability in
``capability_definitions`` (usage/error history and admin suspension are kept).
"""

from __future__ import annotations

import importlib
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.capabilities import policies
from nemesis.capabilities.runtime import REGISTRY, CapabilityDefinition, register
from nemesis.core.errors import AppError, NotFoundError
from nemesis.domain.enums import CapabilityAvailability
from nemesis.domain.models import Agent, CapabilityDefinitionRecord

logger = logging.getLogger("nemesis.capabilities.catalog")

# Documented categories. NOT a closed set: plugins may add any slug.
CATEGORIES: tuple[str, ...] = (
    "research", "browser", "coding", "terminal", "filesystem", "data_analysis", "mathematics",
    "image_generation", "image_editing", "video_generation", "audio_generation", "automation", "communication",
    "databases", "api_integration", "software_building", "testing", "agent_collaboration",
    "technology_acquisition", "world_simulation", "nemesis_development",
    # internal categories used by the Phase 02 capabilities
    "agent_self", "memory", "planning", "artifacts", "skills", "custom_tools", "media",
)
CATEGORY_RE = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")


class CapabilityPlugin(Protocol):
    """Typed plugin interface. A plugin module exposes ``PLUGIN`` implementing this."""

    name: str
    version: str

    def definitions(self) -> list[CapabilityDefinition]: ...


@dataclass(frozen=True)
class StaticPlugin:
    name: str
    version: str
    defs: tuple[CapabilityDefinition, ...]

    def definitions(self) -> list[CapabilityDefinition]:
        return list(self.defs)


PLUGIN_MODULES: tuple[str, ...] = (
    "nemesis.artifacts.capabilities",
    "nemesis.research.capabilities",
    "nemesis.sandbox.capabilities",
    "nemesis.forge.capabilities",
    "nemesis.acquisition.capabilities",
    "nemesis.skills.capabilities",
    "nemesis.integrations.capabilities",
)

_lock = threading.Lock()
_loaded: dict[str, str] = {}  # plugin name -> version
_imported: set[str] = set()
_last_sync = float("-inf")


def validate_definition(defn: CapabilityDefinition) -> None:
    if not KEY_RE.match(defn.id):
        raise ValueError(f"Invalid capability id '{defn.id}'")
    if not CATEGORY_RE.match(defn.category):
        raise ValueError(f"Invalid capability category '{defn.category}'")
    for perm in defn.agent_permissions:
        if perm not in policies.AGENT_PERMISSIONS:
            raise ValueError(f"Capability {defn.id}: unknown agent permission '{perm}'")
    if defn.restricted_scope and defn.restricted_scope not in policies.RESTRICTED_SCOPES:
        raise ValueError(f"Capability {defn.id}: unknown restricted scope '{defn.restricted_scope}'")


def load_plugin(plugin: CapabilityPlugin) -> int:
    added = 0
    for defn in plugin.definitions():
        validate_definition(defn)
        if defn.id not in REGISTRY:
            register(defn)
            added += 1
    _loaded[plugin.name] = plugin.version
    return added


def load_plugins() -> dict[str, str]:
    """Import every configured plugin module once (idempotent, thread-safe)."""
    with _lock:
        for module_name in PLUGIN_MODULES:
            if module_name in _imported:
                continue
            module = importlib.import_module(module_name)
            plugin: CapabilityPlugin = module.PLUGIN
            load_plugin(plugin)
            _imported.add(module_name)
    return dict(_loaded)


def _record_values(defn: CapabilityDefinition) -> dict[str, Any]:
    ok, reason = defn.current_availability()
    return dict(
        name=defn.name, description=defn.description, version=defn.version, category=defn.category,
        input_schema=defn.input_model.model_json_schema(), output_schema=defn.output_json_schema(),
        adapter=defn.handler_ref or f"{defn.handler.__module__}.{defn.handler.__name__}",
        required_permissions=list(defn.agent_permissions) + ([defn.restricted_scope] if defn.restricted_scope else []),
        dependencies=list(defn.dependencies), resource_requirements=defn.resource_requirements,
        estimated_cost=defn.estimated_cost, timeout_seconds=defn.timeout_seconds,
        supports_cancellation=defn.supports_cancellation, validation_status=defn.validation_status,
        trust_status=defn.trust_status,
        availability=CapabilityAvailability.ACTIVE.value if ok else (
            defn.availability if defn.availability != "available" else CapabilityAvailability.UNAVAILABLE.value),
        availability_reason=reason[:500], license=defn.license, provenance=defn.provenance,
        installation_status=defn.installation_status, owner=defn.owner, compatibility=defn.compatibility,
        risk_level=defn.risk_level, requires_network=defn.requires_network, requires_sandbox=defn.requires_sandbox,
        requires_owner_authorization=bool(defn.restricted_scope), is_paid=defn.is_paid, source=defn.source,
    )


def sync_catalog(session: Session, *, force: bool = False) -> int:
    """Upsert code-defined capabilities into ``capability_definitions``."""
    global _last_sync
    load_plugins()
    if not force and time.monotonic() - _last_sync < 30:
        return 0
    policies.ensure_builtin(session)
    existing = {r.key: r for r in session.scalars(select(CapabilityDefinitionRecord).where(
        CapabilityDefinitionRecord.key.in_(list(REGISTRY))))}
    for key, defn in REGISTRY.items():
        values = _record_values(defn)
        row = existing.get(key)
        if row is None:
            session.add(CapabilityDefinitionRecord(key=key, **values))
        else:
            for k, v in values.items():
                if getattr(row, k) != v:
                    setattr(row, k, v)
            if row.admin_suspended:
                row.availability = CapabilityAvailability.SUSPENDED.value
    session.flush()
    _last_sync = time.monotonic()
    return len(REGISTRY)


def resolve(session: Session, key: str) -> CapabilityDefinition | None:
    """Executable definition for ``key`` (code registry first, then forged tools)."""
    load_plugins()
    defn = REGISTRY.get(key)
    if defn is not None:
        return defn
    record = session.get(CapabilityDefinitionRecord, key)
    if record is None or record.source != "forge":
        return None
    from nemesis.forge.runtime import definition_from_record

    return definition_from_record(session, record)


def record_for(session: Session, key: str) -> CapabilityDefinitionRecord | None:
    return session.get(CapabilityDefinitionRecord, key)


def list_records(session: Session, category: str | None = None) -> list[CapabilityDefinitionRecord]:
    sync_catalog(session)
    stmt = select(CapabilityDefinitionRecord).order_by(CapabilityDefinitionRecord.category, CapabilityDefinitionRecord.key)
    if category:
        stmt = stmt.where(CapabilityDefinitionRecord.category == category)
    return list(session.scalars(stmt))


def serialize_record(r: CapabilityDefinitionRecord) -> dict[str, Any]:
    return {
        "id": r.key, "name": r.name, "description": r.description, "version": r.version, "category": r.category,
        "input_schema": r.input_schema, "output_schema": r.output_schema, "adapter": r.adapter,
        "required_permissions": r.required_permissions, "dependencies": r.dependencies,
        "resource_requirements": r.resource_requirements, "estimated_cost": r.estimated_cost,
        "timeout_seconds": r.timeout_seconds, "supports_cancellation": r.supports_cancellation,
        "validation_status": r.validation_status, "trust_status": r.trust_status, "availability": r.availability,
        "availability_reason": r.availability_reason, "license": r.license, "provenance": r.provenance,
        "installation_status": r.installation_status, "owner": r.owner, "compatibility": r.compatibility,
        "risk_level": r.risk_level, "requires_network": r.requires_network, "requires_sandbox": r.requires_sandbox,
        "requires_owner_authorization": r.requires_owner_authorization, "is_paid": r.is_paid, "source": r.source,
        "forge_project_id": str(r.forge_project_id) if r.forge_project_id else None,
        "admin_suspended": r.admin_suspended, "usage_count": r.usage_count, "error_count": r.error_count,
        "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None, "last_error": r.last_error,
    }


def set_suspended(session: Session, key: str, suspended: bool, *, actor_user_id: uuid.UUID) -> CapabilityDefinitionRecord:
    from nemesis.audit.service import audit
    from nemesis.events.service import record_event

    sync_catalog(session)
    row = session.get(CapabilityDefinitionRecord, key)
    if row is None:
        raise NotFoundError("Capability not found")
    if key in {"capability.request", "improvement.propose"} and suspended:
        raise AppError("Core reporting capabilities cannot be suspended", code="core_capability")
    row.admin_suspended = suspended
    row.availability = CapabilityAvailability.SUSPENDED.value if suspended else row.availability
    if not suspended:
        defn = resolve(session, key)
        ok = defn.current_availability()[0] if defn else False
        row.availability = CapabilityAvailability.ACTIVE.value if ok else CapabilityAvailability.UNAVAILABLE.value
    audit(session, action="capability.suspend" if suspended else "capability.unsuspend", actor_user_id=actor_user_id,
          target_type="capability", target_id=key)
    record_event(session, "capability.suspended" if suspended else "capability.unsuspended", actor_user_id=actor_user_id,
                 payload={"capability": key})
    return row


def agent_view(session: Session, agent: Agent) -> list[dict[str, Any]]:
    """Every capability with this agent's honest status: usable / not permitted / unavailable / suspended."""
    out = []
    for r in list_records(session):
        defn = resolve(session, r.key)
        if defn is None:
            continue
        allowed, how = policies.permits(session, agent, defn)
        available, reason = defn.current_availability()
        if r.admin_suspended:
            status, detail = "suspended", "suspended by an administrator"
        elif not available:
            status, detail = "unavailable", reason
        elif defn.restricted_scope:
            status, detail = "requires_authorization", policies.RESTRICTED_SCOPES[defn.restricted_scope]
        elif allowed:
            status, detail = "usable", how
        else:
            status, detail = "not_permitted", how
        out.append({"id": r.key, "name": r.name, "category": r.category, "status": status, "detail": detail,
                    "source": r.source, "risk_level": r.risk_level})
    return out


def usable_for_agent(session: Session, agent_id: uuid.UUID) -> list[CapabilityDefinition]:
    """Capabilities offered to the model in a cognitive cycle (permitted, available, not suspended).

    Restricted capabilities are listed too: invoking them creates an owner
    authorization request instead of executing."""
    agent = session.get(Agent, agent_id)
    if agent is None:
        return []
    sync_catalog(session)
    suspended = set(session.scalars(select(CapabilityDefinitionRecord.key).where(
        CapabilityDefinitionRecord.admin_suspended.is_(True))))
    forged = list(session.scalars(select(CapabilityDefinitionRecord.key).where(
        CapabilityDefinitionRecord.source == "forge",
        CapabilityDefinitionRecord.availability == CapabilityAvailability.ACTIVE.value)))
    out: list[CapabilityDefinition] = []
    for key in list(REGISTRY) + forged:
        if key in suspended:
            continue
        defn = resolve(session, key)
        if defn is None or not defn.current_availability()[0]:
            continue
        if policies.permits(session, agent, defn)[0]:
            out.append(defn)
    return out
