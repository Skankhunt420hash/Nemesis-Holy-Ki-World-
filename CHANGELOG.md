# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/), versions follow SemVer.

## [0.3.0] — 2026-12-14 — Phase 03: Universal Capability Engine

### Added
- **Universal Capability Engine**: typed capability plugins (7 plugins, 42 capabilities) with full metadata
  (category, version, risk, cost, network/sandbox needs, timeout, licence, provenance, input/output schema),
  28 extensible categories, catalogue mirrored to `capability_definitions`, admin suspension, normalised availability
  and per-agent status (usable / requires_authorization / not_permitted / unavailable / suspended).
- **Central execution broker** (`capabilities/broker.py`): one path for cycles, skills, owner runs and worker
  jobs; permission, restricted-scope authorization, daily limits, timeouts, cancellation, output validation,
  `capability_executions` + audit + events. Unknown capabilities become capability requests **and**
  deduplicated acquisition projects.
- **Autonomy policies**: built-in Observer, Researcher, Developer, Entrepreneur, Scientist; custom policies;
  auto-activation of safe goal categories; restricted scopes can never be pre-authorized; per-use owner
  approvals (single-use, bound to agent + capability + arguments) executed by the worker.
- **Real web research**: `web.search` (GitHub, npm, PyPI, optional SearXNG), `web.fetch`, `web.extract`,
  `web.compare_sources`, `web.research` (bounded deep-research pipeline by performance mode, cited report
  artifact, research memories as agent claims). Network guard: SSRF / DNS-rebinding / redirect checks,
  robots.txt, per-host rate limits, size/time limits, prompt-injection-safe data blocks.
- **Isolated workspaces & Docker sandbox**: per-agent workspaces with quotas, traversal/symlink protection,
  export; sandbox image `nemesis-sandbox:0.3`; `terminal.run`, `code.run_python`, `code.run_tests`,
  `workspace.*`, `git.commit`, `deps.request_install` / `deps.install` (allowlist + authorization).
- **Artifact storage** with checksums, provenance, quotas, access levels, zip export, safe downloads.
- **Tool Forge & Connector Builder**: static AST checks, sandbox test harness with owner-written test cases and
  output-schema validation, model-driven development with bounded repair, versions + rollback, registration as
  `tool.<slug>` / `connector.<slug>` capabilities, live verification for connectors, zip export.
- **Capability acquisition**: lifecycle (missing → researching → … → active / failed / rejected) with dedupe,
  collaborators, attempt budgets, failed-approach memory; **Technology Hunter** (registry candidates + cited
  model proposal stored as an artifact).
- **Skill library**: versioned skills, validation, trust levels, assignment, OpenClaw `SKILL.md` import/export.
- **Integrations** (all disabled by default, owner-configured): OpenHands, OpenClaw, ComfyUI (`media.generate_image`),
  SearXNG, OmniRoute provider kind; integration status matrix.
- **Model router**: per-task-kind routes (global or per agent) with fallback; provider cost classes
  (local / free_tier / paid / unknown); reproducible benchmark suite `nb-1` (10 fixed cases, temperature 0).
- **Cancellation**: cancellable model waits; jobs report `cancel_state` (`pending`, `stopped`,
  `abandoned_upstream_model_call`).
- API: 72 new endpoints (`api/engine.py`, `api/lab.py`); new permissions for capabilities, authorizations,
  policies, artifacts, workspaces, forge, skills, acquisition, integrations.
- Frontend: Genesis Laboratory machines **Tool Fabricator, Technology Scanner, API Connector, Research Reactor,
  Neural Architect, Invention Engine, Universal Archive, Skill Injector**; agent profile tabs capabilities,
  executions, workspace, research, skills, models.
- Migration `0003_capability_engine` (17 new tables; `ai_providers.kind` accepts `omniroute`).
- Docker Compose: worker service, artifact/workspace volume, backend healthcheck.
- `scripts/demo_orion_phase03.py` (`make demo-orion-phase03`), `scripts/run_benchmark.py`, `make sandbox-image`.
- ADR 0005, `docs/integrations.md`.

### Changed
- FastAPI startup uses a lifespan handler (plugins load, interrupted benchmarks marked).
- Cognitive cycles execute capabilities through the broker; agents with no policy and no grants may not use
  capabilities.
- Version 0.3.0.

### Fixed (found during Phase 03)
- Migration: `ai_providers` kind constraint rejected `omniroute`.
- Approving an authorization for a never-started agent failed with `agent_busy` (agent now moves CREATED → IDLE).
- Skill validation did not see freshly loaded capability keys.
- Capability job results were lost because the job row was reloaded before flushing (regression test added).
- Tool Forge gave reasoning models only 1,600 output tokens: Qwen3 spent them all inside `<think>` and returned no
  code → configurable `NEMESIS_FORGE_MAX_OUTPUT_TOKENS` (default 4096); empty outputs are noted on the version.
- Benchmark/demo scripts now set `PYTHONPATH`; catalogue sync cache reset between tests.

## [0.2.0] — 2026-12-12 — Phase 02: Genesis Engine

### Added
- **Genesis Agent Engine**: agent creation with generated or chosen names, species presets (human, robot, alien,
  chicken, cow, fox, owl, cat, custom), intelligent agents vs ordinary simulated creatures, specialization,
  identity (personality, appearance, biography, communication style, interests, motivations), logical workspace,
  world/dimension placement, position, digital age, initial goals, budgets, population limit.
- **Digital DNA** (schema v1, versioned & immutable history): create, edit, history, export/import
  (`nemesis.digital-dna`), copy between agents, clone inheritance. No weakness/penalty fields.
- **Neural Brain**: provider registry (`ai_providers`), adapters for OpenAI-compatible servers and Ollama over plain
  HTTP, connection test, model discovery, timeouts, transport retries, error classification, cancellation checks,
  usage tracking, context-limit-aware prompt sizing, secrets only via `NEMESIS_PROVIDER_*` env var names, paid
  providers blocked by default, test-only mock provider.
- **Cognitive Engine**: bounded 10-step cycle with validated schemas (AgentObservation, AgentDecision/AgentPlan,
  TaskResult, AgentEvaluation, PlanReview, CapabilityRequest, ImprovementProposal, AgentEvent), structured-output
  validation with bounded retries, `<think>` stripping, system-measured findings (missing tool/permission, budget,
  failed task, invalid output, repeated mistake).
- **Goal engine** (10 categories, sub-goals, status transitions, progress, latest plan; agent goals start as proposals).
- **Eternal Memory**: six kinds (episodic, semantic, procedural, social, goal, failure), trust levels
  (system_observed, owner_provided, agent_claim, verified), importance, confidence, dedupe by normalised hash,
  PostgreSQL full-text search, export, deletion, confidential flag.
- **Autonomous Agent Scheduler**: persistent `scheduler_jobs` with leases (SKIP LOCKED), one open job per agent,
  lease heartbeat, expired-lease recovery, global and per-agent autonomy switches (default off), concurrency
  limits, schedule states, emergency stop integration; worker process `python -m nemesis.worker` (`make worker`).
- **Performance modes**: ECO, NORMAL, ULTRA SPEED, DEEP THINKING (plan review), EVOLUTION (improvement focus), CUSTOM
  (validated overrides), all clamped to global caps.
- **Budgets**: per-agent and global daily model calls, tokens and capability calls; runtime accounting.
- **Communication**: owner ↔ agent conversations answered by the agent's real model (task proposals require
  approval); agent-to-agent internal messages with hourly limit, thread cap and loop protection.
- **Capability registry runtime**: 8 internal capabilities with schemas, permissions, grants/revocation, audit.
- **Clone engine** with selectable inheritance, generation/clone limits, lineage view.
- **Migration** between worlds/dimensions with history and `agent.migrated` events.
- API: ~60 new endpoints (providers, genesis catalogue, agent profile/DNA/goals/tasks/memories/capabilities/
  requests/proposals/cycles/jobs/controls/clone/lineage/location/migrations/conversations/messages, scheduler,
  emergency-stop release, world/dimension agent listings). New permissions.
- Frontend: **Genesis Laboratory** (Genesis Tank, DNA Editor, Neural Brain Console, Clone Chamber, Memory Scanner,
  Intelligence Scanner, Evolution Monitor, Life Support Console; other machines marked Planned) and **Agent
  Management Center** (filters, profile tabs, controls, cycle inspector, memory, evolution, conversation,
  configuration, scheduler & global emergency stop).
- Migration `0002_genesis_engine` (12 new tables, extended agent/memory/task/budget tables, data backfill).
- `scripts/demo_orion.py` (`make demo-orion`): real end-to-end ORION C-63 demonstration; report in `docs/demo/`.
- ADR 0004 (Genesis runtime).

### Changed
- `POST /agents` now uses the Genesis creation pipeline (backwards compatible with Phase 01 payloads).
- Emergency stop also blocks scheduling and cancels queued/running cycles until released.
- `/system/settings` reports `agent_runtime_available: true`; version 0.2.0, phase 02.

### Fixed (found by Phase 02 tests / real-model runs)
- Invalid custom performance limits and invalid DNA import documents returned HTTP 500 → now 400 with details.
- Schema inlining dropped object properties literally named `title` (e.g. task proposals).
- llama.cpp grammar compilation failed (and crashed the model server) on `maxLength` constraints → relaxed
  transport schema with strict server-side validation.
- `prompt_only` providers never received the schema text.
- Provider health was lost when the failing call's transaction rolled back → recorded in an isolated transaction.
- Connection tests contacted paid providers even when paid services were disabled.
- A slow model call could outlive the job lease → lease heartbeat thread.
- Real small model filed a capability request named `capability.request` → such requests are now rejected with
  a corrective message; capability-request dedupe no longer treats `_`/`%` as wildcards.

## [0.1.0] — 2026-12-12 — Phase 01: Foundation & Core Architecture

### Added
- Permanent documentation: constitution, 22-phase roadmap, architecture, security policy, development status, CLAUDE.md, ADRs 0001–0003.
- Backend (FastAPI): env-based config with mandatory strong secret, JSON structured logging with request ids, uniform error envelope, health/readiness/version endpoints, OpenAPI docs.
- PostgreSQL schema for 21 foundation tables via Alembic migration `0001_initial`.
- Authentication (opaque hashed session tokens, scrypt passwords), RBAC with four roles, admin user management, role changes with session revocation, audit log API, emergency stop.
- World service: create/list/get/update worlds with validated configuration, optimistic versioning, primary dimension with designation and coordinates; portal registration with validation (no self-portals, no duplicates, missing-world detection, limits).
- Agent foundation: agent records with identity, lifecycle state machine with actor rules, persistent transition history, runtime interface contracts, capability registry contract.
- Persistent system events with cursor polling API and post-commit subscriber hook.
- CLI: `create-user`, `seed-genesis` (GENESIS C-63 development fixture), `list-users`.
- Frontend (React/TS/Vite): NEMESIS dark interface, 10-module navigation with planned modules marked, login, Command Center (live health/readiness/version/events), Multiverse (worlds + portals + portal registration), World Builder (create + configure), Agents (records + administrative transitions), System Settings. PWA manifest.
- Tests: 186 backend tests (pytest, real PostgreSQL), 12 frontend tests (Vitest); production build.
- Docker: backend/frontend Dockerfiles and `docker-compose.yml` (unverified — no Docker daemon available during Phase 01).
