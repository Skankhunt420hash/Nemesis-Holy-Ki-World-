# Architecture (Phase 01)

## Overview

```
┌──────────────────────────┐   /api (Vite proxy / nginx)   ┌───────────────────────────────┐
│ frontend (React + TS)    │ ─────────────────────────────▶ │ backend (FastAPI, Python 3.13)│
│ hash-routed modules      │ ◀───────── JSON ───────────── │ /api/v1/...                   │
└──────────────────────────┘                                │  core · security · audit      │
                                                            │  events · worlds · agents     │
                                                            │  capabilities (contracts)     │
                                                            └──────────────┬────────────────┘
                                                                           │ SQLAlchemy 2 / psycopg 3
                                                                    ┌──────▼──────┐
                                                                    │ PostgreSQL  │  (Alembic migrations)
                                                                    └─────────────┘
```

## Repository structure

| Path | Purpose |
|------|---------|
| `backend/nemesis/core` | Configuration (env-based), structured logging, error model, DB engine/sessions |
| `backend/nemesis/security` | Password hashing, opaque session tokens, RBAC permissions, auth dependencies, rate limiting, default-deny guards |
| `backend/nemesis/audit` | Append-only audit log writer |
| `backend/nemesis/events` | Persistent system events + post-commit in-process publish hook (future WebSocket/SSE) |
| `backend/nemesis/domain` | SQLAlchemy models + enums for all foundation entities |
| `backend/nemesis/worlds` | World/dimension/portal schemas, service, router (World Builder foundation) |
| `backend/nemesis/agents` | Lifecycle state machine, runtime interfaces (Protocols), agent record service/router |
| `backend/nemesis/capabilities` | Capability descriptor & registry contract (Phase 03) |
| `backend/nemesis/business`, `simulation` | Module boundaries reserved for later phases (docstrings only) |
| `backend/nemesis/api` | System, auth, admin, events routers |
| `backend/nemesis/fixtures` | Clearly labelled development fixtures (GENESIS C-63) |
| `backend/migrations` | Alembic migrations |
| `backend/tests` | Pytest suite (real PostgreSQL) |
| `frontend/src` | API client, auth context, layout, views, tests |
| `docs/adr` | Architecture decision records |

## Conventions
- Python modules: `snake_case`; one bounded context per package with `schemas.py` (Pydantic I/O),
  `service.py` (business logic, takes a `Session`), `router.py` (HTTP only).
- Services never commit; routers commit once per request after the service returns
  (so commit failures are reported to the client).
- Every state change writes an `AuditLog` row and a `SystemEvent` row in the same transaction.
- Enum-like columns are strings guarded by `CHECK` constraints (forward-compatible).
- API: `/api/v1`, JSON, error envelope `{"error": {code, message, request_id, details?}}`.
- Frontend: views in `src/views`, shared UI in `src/components`, all HTTP in `src/api/client.ts`.

## Domain model (foundation)
`User`, `AuthSession`, `World` (1-n `Dimension`), `PortalConnection` (world→world, unique pair,
no self-loops), `Agent` (1-1 `AgentIdentity`, 1-n `AgentStateTransition`, `AgentCapability`,
`AgentMemory`, `AgentTask`), `Civilization`→`Kingdom` (fictional authority), `Company`
(`CHECK is_simulated = true`) → `Product`, `LaboratoryMachine`, `Experiment`, `SocialPost`
(`work_reference` to real artifacts), `SystemEvent`, `AuditLog`, `ResourceBudget`.

Only Users/Sessions, Worlds/Dimensions/Portals, Agents/Identities/Transitions, Events and
Audit logs have behaviour in Phase 01. The rest are schema foundations.

## Agent lifecycle
States: `created, idle, queued, thinking, executing, waiting_for_approval, paused, failed,
completed, archived`. Transition table in `nemesis/agents/lifecycle.py`. Actors:
- `user` (operator via API) may only enter administrative states `idle, paused, archived`;
- `runtime` (future scheduler) may enter work states;
- `system` (safety mechanisms) may enter `paused, failed` — used by emergency stop.

## Real-time foundation
`GET /api/v1/events?after_id=N` is a cursor-based polling feed. `nemesis.events.service.subscribe()`
receives every event after commit; a WebSocket/SSE transport (Phase 13) will attach there.

## Extension points
Marked `# EXTENSION:` in `domain/models.py`; runtime contracts in `agents/interfaces.py`
(`LLMProvider`, `ToolExecutor`, `MemoryStore`, `TaskScheduler`, `CapabilityDiscovery`,
`PermissionChecker`, `BudgetTracker`, `ExecutionBudget`, `PerformanceMode`).

See `docs/adr/` for decisions.
