from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from nemesis import PHASE, PHASE_NAME, __version__
from nemesis.core.config import get_settings
from nemesis.core.database import check_database
from nemesis.security.deps import Principal, get_principal

router = APIRouter(prefix="/system", tags=["system"])
logger = logging.getLogger("nemesis.system")

EXPECTED_REVISION = "0003_capability_engine"


@router.get("/health")
def health() -> dict:
    """Liveness: the process is up and serving requests."""
    return {"status": "ok"}


@router.get("/ready")
def ready() -> JSONResponse:
    """Readiness: database reachable and schema migrated."""
    checks: dict[str, dict] = {}
    try:
        _, revision = check_database()
        checks["database"] = {"ok": True}
        checks["migrations"] = {"ok": revision == EXPECTED_REVISION, "revision": revision, "expected": EXPECTED_REVISION}
    except Exception as exc:
        logger.warning("readiness_db_failed", extra={"error_type": type(exc).__name__})
        checks["database"] = {"ok": False}
        checks["migrations"] = {"ok": False}
    is_ready = all(c["ok"] for c in checks.values())
    return JSONResponse({"status": "ready" if is_ready else "not_ready", "checks": checks}, status_code=200 if is_ready else 503)


@router.get("/version")
def version() -> dict:
    return {"name": "NEMESIS HOLY AGENT WORLD", "version": __version__, "phase": PHASE, "phase_name": PHASE_NAME}


@router.get("/settings")
def settings_view(_: Principal = Depends(get_principal)) -> dict:
    """Non-secret runtime settings, for authenticated users."""
    s = get_settings()
    return {
        "environment": s.env.value,
        "external_execution_enabled": s.external_execution_enabled,
        "paid_services_enabled": s.paid_services_enabled,
        "max_worlds": s.max_worlds,
        "max_portals_per_world": s.max_portals_per_world,
        "session_ttl_minutes": s.session_ttl_minutes,
        "agent_runtime_available": True,
        "allow_mock_provider": s.allow_mock_provider,
        "global_max_concurrent_cycles": s.global_max_concurrent_cycles,
        "realtime_transport_available": False,
    }
