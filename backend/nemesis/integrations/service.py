"""Integration registry (OpenHands, OpenClaw, ComfyUI, SearXNG).

Owner-only configuration. Secrets are never stored: ``api_key_env`` names a
server environment variable (``NEMESIS_INTEGRATION_*``). Integrations start
DISABLED; ``verification_status`` only becomes ``live_verified`` after a real
kind-specific probe succeeded against the configured endpoint.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.errors import AppError, ConflictError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import IntegrationKind, VerificationStatus
from nemesis.domain.models import Integration, MediaJob
from nemesis.events.service import record_event
from nemesis.integrations import http
from nemesis.integrations.adapters import ADAPTERS, Adapter

CONFIG_KEYS = {
    "openhands": {"llm_model", "llm_base_url", "llm_api_key_env", "working_dir"},
    "openclaw": {"session_key", "probe_tool", "allowed_tools"},
    "comfyui": {"workflow", "prompt_node", "prompt_field", "output_node"},
    "searxng": {"categories", "language"},
}


def _validate(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    kind = IntegrationKind(kind).value
    out = dict(data)
    if "base_url" in out:
        try:
            out["base_url"] = http.validate_base_url(out["base_url"])
        except ValueError as exc:
            raise AppError(str(exc), code="invalid_base_url") from exc
    env = out.get("api_key_env")
    if env and not http.API_KEY_ENV_PATTERN.match(env):
        raise AppError("api_key_env must look like NEMESIS_INTEGRATION_<NAME>_KEY", code="invalid_api_key_env")
    cfg = out.get("config")
    if cfg is not None:
        unknown = set(cfg) - CONFIG_KEYS[kind]
        if unknown:
            raise AppError(f"Unknown config keys for {kind}: {sorted(unknown)}", code="invalid_config")
        llm_env = cfg.get("llm_api_key_env")
        if llm_env and not http.API_KEY_ENV_PATTERN.match(llm_env):
            raise AppError("llm_api_key_env must look like NEMESIS_PROVIDER_<NAME>_KEY", code="invalid_api_key_env")
    return out


def create(session: Session, data: dict[str, Any], *, actor_user_id: uuid.UUID) -> Integration:
    data = _validate(data["kind"], data)
    if session.scalar(select(Integration.id).where(Integration.name == data["name"])):
        raise ConflictError("An integration with this name exists", code="integration_duplicate")
    row = Integration(kind=data["kind"], name=data["name"], base_url=data["base_url"],
                      api_key_env=data.get("api_key_env"), enabled=False, config=data.get("config") or {},
                      timeout_seconds=float(data.get("timeout_seconds") or 30.0))
    session.add(row)
    session.flush()
    audit(session, action="integration.create", actor_user_id=actor_user_id, target_type="integration",
          target_id=row.id, details={"kind": row.kind, "name": row.name, "base_url": row.base_url})
    record_event(session, "integration.created", actor_user_id=actor_user_id,
                 payload={"integration_id": str(row.id), "kind": row.kind})
    return row


def get(session: Session, integration_id: uuid.UUID) -> Integration:
    row = session.get(Integration, integration_id)
    if row is None:
        raise NotFoundError("Integration not found")
    return row


def update(session: Session, row: Integration, changes: dict[str, Any], *, actor_user_id: uuid.UUID) -> Integration:
    changes = _validate(row.kind, changes)
    endpoint_changed = False
    for key in ("name", "base_url", "api_key_env", "config", "timeout_seconds", "enabled"):
        if key in changes and changes[key] is not None:
            if key in ("base_url", "api_key_env", "config") and getattr(row, key) != changes[key]:
                endpoint_changed = True
            setattr(row, key, changes[key])
    if endpoint_changed:  # a different endpoint must be verified again
        row.verification_status = VerificationStatus.IMPLEMENTED_NOT_LIVE_VERIFIED.value
        row.status = "unknown"
    audit(session, action="integration.update", actor_user_id=actor_user_id, target_type="integration",
          target_id=row.id, details={"fields": sorted(k for k, v in changes.items() if v is not None)})
    record_event(session, "integration.updated", actor_user_id=actor_user_id,
                 payload={"integration_id": str(row.id), "enabled": row.enabled})
    return row


def delete(session: Session, row: Integration, *, actor_user_id: uuid.UUID) -> None:
    audit(session, action="integration.delete", actor_user_id=actor_user_id, target_type="integration",
          target_id=row.id, details={"kind": row.kind, "name": row.name})
    record_event(session, "integration.deleted", actor_user_id=actor_user_id, payload={"integration_id": str(row.id)})
    session.delete(row)


def adapter(row: Integration) -> Adapter:
    return ADAPTERS[row.kind](row.base_url, row.api_key_env, row.config or {}, row.timeout_seconds)


def test_connection(session: Session, row: Integration, *, actor_user_id: uuid.UUID | None) -> dict[str, Any]:
    try:
        result = adapter(row).probe()
    except Exception as exc:  # network errors are reported, not raised
        result = None
        error = f"{type(exc).__name__}: {exc}"[:300]
    row.last_checked_at = utcnow()
    if result is None:
        row.status, row.last_error = "offline", error
        out = {"ok": False, "error": error}
    else:
        row.status = "online" if result.ok else "offline"
        row.last_error = None if result.ok else (result.error or "probe failed")[:500]
        row.last_latency_ms = result.latency_ms
        if result.ok:
            row.version_info = result.version
            row.compatibility = result.compatibility
        if result.ok and result.verified:
            row.verification_status = VerificationStatus.LIVE_VERIFIED.value
        out = {"ok": result.ok, "verified": result.verified, "latency_ms": result.latency_ms,
               "version": result.version, "compatibility": result.compatibility, "error": result.error,
               "detail": result.detail}
    audit(session, action="integration.test", actor_user_id=actor_user_id, target_type="integration", target_id=row.id,
          outcome="success" if out["ok"] else "failure", details={"ok": out["ok"], "error": (out.get("error") or "")[:200]})
    record_event(session, "integration.tested", actor_user_id=actor_user_id,
                 payload={"integration_id": str(row.id), "kind": row.kind, "ok": out["ok"],
                          "verification_status": row.verification_status})
    return out


def active(session: Session, kind: str) -> Integration | None:
    """The enabled, live-verified integration of a kind (first by name)."""
    return session.scalar(select(Integration).where(
        Integration.kind == kind, Integration.enabled.is_(True),
        Integration.verification_status == VerificationStatus.LIVE_VERIFIED.value).order_by(Integration.name).limit(1))


def serialize(row: Integration) -> dict[str, Any]:
    return {"id": str(row.id), "kind": row.kind, "name": row.name, "base_url": row.base_url,
            "api_key_env": row.api_key_env, "api_key_configured": bool(http.api_key(row.api_key_env)),
            "enabled": row.enabled, "status": row.status, "verification_status": row.verification_status,
            "version_info": row.version_info, "compatibility": row.compatibility, "config": row.config,
            "timeout_seconds": row.timeout_seconds,
            "last_checked_at": row.last_checked_at.isoformat() if row.last_checked_at else None,
            "last_error": row.last_error, "last_latency_ms": row.last_latency_ms}


def serialize_media_job(j: MediaJob) -> dict[str, Any]:
    return {"id": str(j.id), "integration_id": str(j.integration_id), "agent_id": str(j.agent_id) if j.agent_id else None,
            "workflow": j.workflow, "remote_id": j.remote_id, "status": j.status, "inputs": j.inputs,
            "artifact_ids": j.artifact_ids, "error": j.error, "created_at": j.created_at.isoformat()}


def status_matrix(session: Session) -> list[dict[str, Any]]:
    """Honest integration status for the UI/report."""
    rows = {r.kind: r for r in session.scalars(select(Integration).order_by(Integration.name))}
    out = []
    for kind in IntegrationKind:
        r = rows.get(kind.value)
        out.append({"kind": kind.value, "configured": r is not None, "enabled": bool(r and r.enabled),
                    "verification_status": r.verification_status if r else
                    VerificationStatus.IMPLEMENTED_NOT_LIVE_VERIFIED.value,
                    "detail": (r.last_error or "") if r else "no endpoint configured"})
    return out
