"""Application factory.

Run with: ``uvicorn --factory nemesis.main:create_app``
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from nemesis import __version__
from nemesis.agents.router import router as agents_router
from nemesis.api.admin import router as admin_router
from nemesis.api.auth import router as auth_router
from nemesis.api.engine import router as engine_router
from nemesis.api.lab import router as lab_router
from nemesis.api.events import router as events_router
from nemesis.api.system import router as system_router
from nemesis.brain.router import router as providers_router
from nemesis.genesis.router import router as genesis_router
from nemesis.scheduler.router import router as scheduler_router
from nemesis.core.config import get_settings
from nemesis.core.errors import install_error_handlers
from nemesis.core.logging import configure_logging, request_id_var
from nemesis.worlds.router import router as worlds_router

logger = logging.getLogger("nemesis.http")

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    from nemesis.brain import benchmark
    from nemesis.capabilities import catalog
    from nemesis.core.database import session_scope

    catalog.load_plugins()
    try:
        with session_scope() as s:
            benchmark.mark_interrupted(s)
    except Exception:  # database not reachable yet: /ready reports it
        logger.warning("benchmark_recovery_skipped", exc_info=True)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    docs = settings.expose_api_docs
    app = FastAPI(
        title="NEMESIS HOLY AGENT WORLD API",
        version=__version__,
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "X-Total-Count"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        incoming = request.headers.get("X-Request-ID", "")
        rid = incoming if 0 < len(incoming) <= 64 and incoming.isascii() else uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        logger.info(
            "request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                "request_id": rid,
            },
        )
        return response

    install_error_handlers(app)

    api = APIRouter(prefix=API_PREFIX)
    for router in (system_router, auth_router, worlds_router, agents_router, genesis_router, providers_router,
                   scheduler_router, events_router, admin_router, engine_router, lab_router):
        api.include_router(router)
    app.include_router(api)
    return app

