# Architecture (Phase 03)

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
| `backend/nemesis/capabilities` | `runtime.py`: registry of 8 internal capabilities, grants, permission/budget-checked execution; `registry.py`: Phase 01 descriptor contract |
| `backend/nemesis/genesis` | Agent creation, Digital DNA (versioned), clone engine, world/dimension assignment, life-support controls, Genesis API router |
| `backend/nemesis/brain` | Neural Brain: provider adapters (OpenAI-compatible, Ollama, test-only mock), error classification, structured output, provider API |
| `backend/nemesis/cognition` | Cognitive engine (bounded cycle), schemas, prompts, goals, performance modes, agent-to-agent messaging |
| `backend/nemesis/memory` | Eternal Memory: dedupe, trust, full-text search, export, deletion |
| `backend/nemesis/communication` | Owner ↔ agent conversations (real model replies, task proposals) |
| `backend/nemesis/scheduler` | Persistent job queue (leases, SKIP LOCKED), worker loop, scheduler API; entry `python -m nemesis.worker` |
| `backend/nemesis/resources` | Budgets: per-agent and global, rolling daily periods |
| `backend/nemesis/capabilities` (Phase 03) | `catalog.py` plugin loading + catalogue sync, `broker.py` central execution path, `policies.py` autonomy policies & restricted scopes, `authorizations.py` per-use owner approvals, `jobs.py` owner capability runs (worker) |
| `backend/nemesis/research` | Network guard (SSRF/robots/rate limits), search providers (GitHub, npm, PyPI, SearXNG), extraction, bounded deep-research engine |
| `backend/nemesis/sandbox` | Docker sandbox runner, per-agent workspaces, terminal/code/test/git/dependency capabilities |
| `backend/nemesis/artifacts` | Artifact storage (checksums, provenance, quotas, export) |
| `backend/nemesis/forge` | Tool Forge / Connector Builder: static checks, sandbox test harness, model development loop, registration of forged capabilities |
| `backend/nemesis/acquisition` | Capability acquisition lifecycle, Technology Hunter |
| `backend/nemesis/skills` | Versioned skill library, SKILL.md import/export |
| `backend/nemesis/integrations` | Owner-configured adapters: OpenHands, OpenClaw, ComfyUI, SearXNG; integration status matrix |
| `backend/nemesis/brain/routing.py`, `benchmark.py` | Per-task model routing with fallback; reproducible benchmark suite |
| `infra/sandbox` | Sandbox image (`nemesis-sandbox:0.3`) |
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
- `runtime` (the Phase 02 cognitive engine / scheduler) may enter work states;
- `system` (safety mechanisms) may enter `paused, failed` — used by emergency stop.

## Real-time foundation
`GET /api/v1/events?after_id=N` is a cursor-based polling feed. `nemesis.events.service.subscribe()`
receives every event after commit; a WebSocket/SSE transport (Phase 13) will attach there.

## Genesis Engine runtime (Phase 02)
```
 owner (UI/API) ──run cycle / start──▶ scheduler_jobs (PostgreSQL, 1 open job per agent)
                                              │ lease (FOR UPDATE SKIP LOCKED) + heartbeat
                                     worker process (python -m nemesis.worker)
                                              │
            ┌──────────── cognitive cycle (bounded: calls · ops · runtime · budgets) ───────────┐
            │ observe (DB) → memories (FTS) → goals → capabilities → DECIDE (model, JSON schema) │
            │ → [PLAN REVIEW] → execute registered capabilities → EVALUATE (model) → persist      │
            └──────────────────────────────┬──────────────────────────────────────────────────────┘
                     brain adapters ───────┴──▶ local model (llama.cpp / Ollama / OpenAI-compatible)
```
- Owner chat calls the model synchronously inside the request (`communication/chat.py`).
- Model output never executes anything directly: only registered, permission-checked capabilities.
- Events: `agent.cycle_started|completed|failed|stopped|blocked`, `agent.cloned`, `agent.migrated`,
  `agent.conversation_reply`, `scheduler.*`, `goal.*`, `memory`-related audits. Activity per agent:
  `GET /events?agent_id=…`.
- Data (33 tables after `0002_genesis_engine`): adds `system_settings`, `ai_providers`, `agent_dna`,
  `agent_goals`, `scheduler_jobs`, `cognitive_cycles`, `conversations`, `conversation_messages`,
  `agent_messages`, `capability_requests`, `improvement_proposals`, `agent_migrations`; extends `agents`,
  `agent_identities`, `agent_memories`, `agent_tasks`, `resource_budgets`.

## Universal Capability Engine (Phase 03)
```
 cognitive cycle ─┐  owner manual run ─┐  worker job (capability / research / forge) ─┐  skill workflow ─┐
                  ▼                    ▼                                              ▼                 ▼
               ┌──────────────────────── broker.invoke ────────────────────────────────────────────────┐
               │ resolve (registry + forged tools) → suspended? → available? → emergency stop / state   │
               │ → cancelled? → permission (policy ∪ grants) → restricted scope → owner authorization   │
               │ → daily limits → run (inline savepoint | isolated thread + timeout + cancel)           │
               │ → validate output → capability_executions + audit + event                              │
               └───────┬───────────────┬────────────────┬──────────────────┬────────────────────────────┘
                       ▼               ▼                ▼                  ▼
                 research/netguard  sandbox (Docker)  artifacts (var/)  integrations (owner-configured)
```
- Unknown capability names → `capability_requests` + deduplicated `acquisition_projects`.
- Forged tools (`tool.*`, `connector.*`) are loaded from `capability_definitions` (source `forge`) and run
  only in the sandbox.
- Restricted scopes create `authorization_requests`; an approval is executed once by the worker.
- Model calls for research / forge / hunter use `brain/routing.py` (task kind → provider/model, fallback,
  cost class check).
- Data (50 tables after `0003_capability_engine`): adds `capability_definitions`, `capability_executions`,
  `autonomy_policies`, `authorization_requests`, `artifacts`, `workspaces`, `research_tasks`,
  `forge_projects`, `forge_versions`, `acquisition_projects`, `skills`, `skill_versions`, `agent_skills`,
  `integrations`, `media_jobs`, `model_assignments`, `model_benchmark_runs`.
- Deployment: `docker-compose.yml` runs db, backend, worker and frontend; the sandbox requires a Docker host
  and is disabled inside the Compose containers (no Docker socket, no host fallback).

## Extension points
Marked `# EXTENSION:` in `domain/models.py`; runtime contracts in `agents/interfaces.py`
(`LLMProvider`, `ToolExecutor`, `MemoryStore`, `TaskScheduler`, `CapabilityDiscovery`,
`PermissionChecker`, `BudgetTracker`, `ExecutionBudget`, `PerformanceMode`).

See `docs/adr/` for decisions.
