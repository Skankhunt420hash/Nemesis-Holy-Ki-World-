"""Executable definitions for forged tools and connectors (dynamic, DB-backed).

A registered forged capability is resolved per call from its catalogue
record; the *active version's* source is loaded and run in a fresh sandbox
container. Inputs/outputs are validated with the project's JSON schemas by
the broker (``json_input_schema`` / ``json_output_schema``).
"""

from __future__ import annotations

import json
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from nemesis.capabilities.broker import CapabilityCancelled, CapabilityFailure
from nemesis.capabilities.runtime import CapabilityContext, CapabilityDefinition, NoInput
from nemesis.core.config import get_settings
from nemesis.core.database import session_scope
from nemesis.domain.enums import CapabilityAvailability, ForgeKind
from nemesis.domain.models import CapabilityDefinitionRecord, ForgeProject, ForgeVersion
from nemesis.sandbox import docker


@dataclass(frozen=True)
class ForgedDefinition(CapabilityDefinition):
    json_input_schema: dict[str, Any] = field(default_factory=dict)
    json_output_schema: dict[str, Any] = field(default_factory=dict)


def _load(project_id: Any) -> tuple[str, str, dict[str, Any], int]:
    with session_scope() as s:
        p = s.get(ForgeProject, project_id)
        if p is None or p.active_version is None:
            raise CapabilityFailure("Forged capability has no active version", code="unavailable")
        v = s.query(ForgeVersion).filter_by(project_id=p.id, version=p.active_version).one()
        if v.status != "passed":
            raise CapabilityFailure("Active version has not passed its tests", code="unavailable")
        return p.kind, v.source_code, dict(p.spec), v.version


def _one(source: str, fn: str, args: list[Any], ctx: CapabilityContext) -> Any:
    from nemesis.forge.service import run_in_sandbox

    if ctx.cancelled():
        raise CapabilityCancelled("Execution cancelled")
    try:
        raw = run_in_sandbox(source, [{"fn": fn, "args": args}], timeout=ctx.remaining(60) or 1, cancel=ctx.cancel)
    except docker.SandboxUnavailable as exc:
        raise CapabilityFailure(f"Sandbox unavailable: {exc}", code="sandbox_unavailable") from exc
    if raw["sandbox"].get("cancelled"):
        raise CapabilityCancelled("Sandbox run cancelled; container was killed")
    parsed = raw["parsed"]
    if parsed is None:
        raise CapabilityFailure(f"Forged tool produced no result ({raw['sandbox'].get('status')})", code="tool_failed")
    if parsed.get("load_error"):
        raise CapabilityFailure("Forged tool failed to load", code="tool_failed")
    res = parsed["results"][0]
    if not res["ok"]:
        raise CapabilityFailure(f"Forged tool error: {res['error']}"[:500], code="tool_failed")
    return res["output"]


def _handler_for(project_id: Any) -> Any:
    def handler(ctx: CapabilityContext, args: Any) -> dict[str, Any]:
        kind, source, spec, version = _load(project_id)
        if kind == ForgeKind.TOOL.value:
            out = _one(source, "run", [args], ctx)
            if not isinstance(out, dict):
                raise CapabilityFailure("Forged tool must return an object", code="tool_failed")
            return out
        return _connector_call(source, spec, args, ctx)

    handler.__name__ = f"forged_{str(project_id)[:8]}"
    return handler


def _connector_call(source: str, spec: dict[str, Any], args: Any, ctx: CapabilityContext) -> dict[str, Any]:
    from nemesis.integrations import http
    from nemesis.research import netguard

    req = _one(source, "build_request", [args], ctx)
    if not isinstance(req, dict) or str(req.get("method", "GET")).upper() != "GET":
        raise CapabilityFailure("Connectors are read-only (GET) in this phase", code="connector_method_refused")
    path = str(req.get("path", ""))
    if "://" in path or path.startswith("//") or ".." in path:
        raise CapabilityFailure("Connector path must be relative to the configured base URL", code="connector_path_refused")
    params = req.get("params") or {}
    if not isinstance(params, dict):
        raise CapabilityFailure("Connector params must be an object", code="tool_failed")
    url = spec["base_url"].rstrip("/") + "/" + path.lstrip("/")
    if params:
        url += "?" + urllib.parse.urlencode({str(k): str(v) for k, v in params.items()})
    netguard.validate_url(url)  # SSRF guard for every agent-triggered request
    headers = {"Accept": "application/json", "User-Agent": get_settings().research_user_agent}
    key = http.api_key(spec.get("api_key_env"))
    if key:
        headers["Authorization"] = f"Bearer {key}"
    status, body, err, ms, _ = http.request("GET", url, headers=headers, timeout=min(30.0, ctx.remaining(30)),
                                           max_bytes=2_000_000)
    if body is None:
        raise CapabilityFailure(f"Connector request failed: {err}"[:300], code="connector_unreachable")
    try:
        decoded: Any = json.loads(body)
    except ValueError:
        decoded = body.decode("utf-8", "replace")[:200_000]
    out = _one(source, "parse", [status or 0, decoded], ctx)
    if not isinstance(out, dict):
        raise CapabilityFailure("Connector parse() must return an object", code="tool_failed")
    return out


def definition_from_record(session: Session, record: CapabilityDefinitionRecord) -> CapabilityDefinition | None:
    if record.forge_project_id is None:
        return None
    is_connector = record.key.startswith("connector.")

    def availability() -> tuple[bool, str]:
        if record.availability != CapabilityAvailability.ACTIVE.value or record.admin_suspended:
            return False, f"forged capability is {record.availability}"
        ok, reason = docker.availability()
        if not ok:
            return ok, reason
        if is_connector and not get_settings().web_research_enabled:
            return False, "connectors need outbound web access (NEMESIS_WEB_RESEARCH_ENABLED=false)"
        return True, ""

    return ForgedDefinition(
        id=record.key, name=record.name, description=record.description, version=record.version,
        input_model=NoInput, handler=_handler_for(record.forge_project_id), required_permission=record.key,
        output_schema=record.output_schema, trust_status=record.trust_status, validation_status=record.validation_status,
        handler_ref="nemesis.forge.runtime", category=record.category,
        agent_permissions=tuple(record.required_permissions) or ("sandbox.execute",),
        timeout_seconds=record.timeout_seconds, supports_cancellation=True, license=record.license,
        provenance=record.provenance, compatibility=record.compatibility, risk_level=record.risk_level,
        requires_network=record.requires_network, requires_sandbox=True, isolated=True,
        availability_check=availability, installation_status=record.installation_status, owner=record.owner,
        source="forge", json_input_schema=record.input_schema, json_output_schema=record.output_schema,
    )
