# Development Status

**Current phase:** 01 — Foundation & Core Architecture · **Version:** 0.1.0 · **Updated:** 2026-12-12
**Phase 01 status:** Complete, with one environment limitation (Docker Compose not executed — see below).

## Acceptance criteria

| Criterion | Status | Evidence |
|-----------|--------|----------|
| Maintainable repository structure | ✅ | See ARCHITECTURE.md |
| Permanent project constitution | ✅ | PROJECT_CONSTITUTION.md |
| All 22 phases documented | ✅ | MASTER_ROADMAP.md |
| Backend starts | ✅ | `uvicorn --factory nemesis.main:create_app` run locally; `/system/ready` → `ready` |
| Frontend starts | ✅ | `vite` dev server run; production build succeeds |
| Frontend communicates with backend | ✅ | Playwright E2E (Chromium): login → create world → save config (v2) → register portal → duplicate portal shows backend 409 message |
| Database operational | ✅ | PostgreSQL 16, migration `0001_initial`, `alembic check` reports no drift; downgrade/upgrade verified |
| World records created and updated | ✅ | API tests + E2E |
| Portal connections registered | ✅ | API tests + E2E |
| Data persists after restart | ✅ | Test `test_data_persists_after_restart` + manual: uvicorn killed and restarted, world still present with same config |
| Agent lifecycle foundations | ✅ | State machine, actor rules, persisted transitions, runtime interfaces |
| Authentication & basic permissions | ✅ | 4-role RBAC, tested allow/deny paths |
| System events recorded | ✅ | Tests for world, portal, agent, permission, security and error events |
| Tests actually executed | ✅ | Results below |
| Known limitations documented | ✅ | Below and SECURITY_POLICY.md |
| Reproducible startup instructions | ✅ (local) / ⚠️ (Docker) | `make` procedure verified; Docker Compose unverified |

## Test results (actually executed, 2026-12-12)

| Command | Result |
|---------|--------|
| `make test-backend` (pytest, PostgreSQL 16) | **186 passed**, 0 failed, 0 warnings |
| `make test-frontend` → `vitest run` | **12 passed** (2 files) |
| `make test-frontend` → `tsc -b && vite build` | success |
| `alembic upgrade head` / `downgrade base` / `upgrade head` / `check` | success, no drift |
| Playwright E2E script (desktop + mobile viewport) | success; only console error was the intentional 409 |

Backend coverage areas: startup, health/readiness/version, structured errors (incl. safe 500s
recorded as `system.error`), config secret validation, default-disabled guards, password hashing,
login/logout/expiry/inactive users, token hashing, RBAC allow/deny + denial audit, admin user
management, role changes (self-change blocked, last owner protected, sessions revoked), login
rate limit, world create/list/get/update, config validation (10 invalid payload shapes), slug and
designation uniqueness, optimistic version conflict, world/portal limits, persistence after
engine restart, GENESIS C-63 fixture, portal validation (self, missing, duplicate, reverse,
one-way pairs), lifecycle table (all 100 state pairs), actor restrictions, emergency stop,
event cursor polling, post-commit subscriber semantics, CLI.

## Implemented functionality
- **Backend API (`/api/v1`)**: `system/{health,ready,version,settings}`, `auth/{login,logout,me}`,
  `worlds` (GET/POST), `worlds/{id}` (GET/PATCH), `worlds/{id}/portals`, `portals` (GET/POST),
  `agents` (GET/POST), `agents/{id}`, `agents/{id}/transitions` (GET/POST), `events`,
  `admin/users` (GET/POST), `admin/users/{id}/role` (PUT), `admin/audit`, `admin/emergency-stop`.
- **Database**: 21 tables (users, auth_sessions, worlds, dimensions, portal_connections, agents,
  agent_identities, agent_state_transitions, agent_capabilities, agent_memories, agent_tasks,
  civilizations, kingdoms, companies, products, laboratory_machines, experiments, social_posts,
  system_events, audit_logs, resource_budgets).
- **Frontend**: Command Center, Multiverse, World Builder, Agents, System Settings are functional;
  Companies, Products, Genesis Laboratory, NEMESIS Social, GOD Mode are marked *Planned*.

## What is NOT implemented (by design for Phase 01)
- No autonomous agent runtime, LLM calls, memory retrieval, tool execution, scheduling or budgets enforcement.
- Civilization, Kingdom, Company, Product, LaboratoryMachine, Experiment, SocialPost, AgentCapability,
  AgentMemory, AgentTask and ResourceBudget are **schema only** (no API, no behaviour).
- World configuration is stored and versioned but drives no simulation; no 3D rendering.
- Portals are registry records; no traversal.
- No WebSocket/SSE; event polling only.

## Known limitations
1. **Docker Compose not verified**: the development container has the Docker CLI but no daemon.
   Dockerfiles and `docker-compose.yml` are written but have never been built or run.
2. Rate limiting is in-memory per process; behind a proxy all clients share one IP bucket.
3. Frontend stores the session token in `sessionStorage`.
4. No account lockout, MFA, or password reset.
5. No automated backups.
6. Readiness checks for a hard-coded expected migration revision (`EXPECTED_REVISION` in
   `nemesis/api/system.py`) that must be bumped with each new migration.
7. Frontend tests are unit/component level; the E2E script was run manually and is not yet part of `make test`.

## Unresolved bugs
None known. Two bugs found during Phase 01 E2E testing were fixed:
- World Builder success message was cleared immediately by the post-save reload.
- HTML `pattern` attributes were invalid under the browser's `v`-flag regex mode.

## Dependencies
- Backend runtime: fastapi 0.168.0, starlette 1.10.0, uvicorn 0.56.0, SQLAlchemy 2.1.10, alembic 1.20.1,
  psycopg[binary] 3.3.10, pydantic 2.14.4, pydantic-settings 2.16.4, email-validator 2.4.0.
- Backend dev: pytest 9.2.0, httpx2 2.18.1.
- Frontend: react/react-dom 19.3.1; dev: vite 8.4.2, @vitejs/plugin-react 6.3.1, typescript 7.0.2,
  vitest 5.1.2, jsdom 31.2.0, @testing-library/react 16.3.3, @testing-library/dom 10.4.2, @types/react(-dom).

## Readiness for Phase 02
Ready. Recommended first decisions for Phase 02 (Genesis Engine):
1. Choose the initial local LLM runtime (OpenAI-compatible local server) behind the `LLMProvider` contract.
2. Add ADR for the memory store (pgvector vs. separate vector DB).
3. Verify Docker Compose on a machine with a Docker daemon.
