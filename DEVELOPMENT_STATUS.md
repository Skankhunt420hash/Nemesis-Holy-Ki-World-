# Development Status

**Current phase:** 02 — Genesis Engine · **Version:** 0.2.0 · **Updated:** 2026-12-12
**Phase 02 status:** Complete. Live AI demonstration executed with a real local model (not mocked).
Phase 03 has **not** been started.

## Phase 02 acceptance

| Requirement | Status | Evidence |
|-------------|--------|----------|
| Pre-flight: docs read, Phase 01 verified, tests run, checkpoint | ✅ | Phase 01: 186 + 12 tests passed before changes; `phase-01-checkpoint` tag created locally (push of the tag was refused by the remote proxy; commit `cb601a8` is on the branch) |
| Genesis Agent Engine (identity, species, creatures vs agents) | ✅ | `nemesis/genesis`, `tests/test_genesis.py` |
| Digital DNA (versioned, edit, history, export, import, clone) | ✅ | `genesis/dna.py`; DNA tests |
| Neural Brain with ≥1 adapter working against a real model | ✅ | OpenAI-compatible adapter verified against Qwen3-1.7B (llama-cpp-python 0.3.38, CPU); Ollama adapter verified only against a fake HTTP server (no Ollama install available) |
| Cognitive engine (bounded cycle, validated schemas, no chain-of-thought) | ✅ | `cognition/engine.py`; `tests/test_cognition.py`; real cycles completed |
| Goals, Eternal Memory, Scheduler, Modes, Budgets | ✅ | tests listed below |
| Owner ↔ agent communication with real model replies | ✅ | real test `test_real_cycle_and_chat` |
| Agent ↔ agent messaging with loop limits | ✅ | `test_agent_messaging_limits` (mock-free: capability calls only) |
| Self-evaluation & improvement proposals | ✅ | persisted in both real demo cycles |
| Capability registry (8 safe capabilities) | ✅ | `capabilities/runtime.py` |
| Clone engine, world/dimension migration | ✅ | tests + demo |
| Genesis Laboratory UI (8 sections) and Agent Management Center | ✅ | Vitest + Playwright check against the real backend (no console errors) |
| Security requirements | ✅ | SECURITY_POLICY.md (Phase 02 section) |
| ORION C-63 real end-to-end demo | ✅ | `docs/demo/orion_c63_report.json` — all 15 steps ok |

## Test results (actually executed, 2026-12-12)

| Command | Result |
|---------|--------|
| `pytest` (PostgreSQL 16, mock-labelled provider where needed) | **248 passed, 2 skipped** (the 2 skipped are the real-model tests, which need `NEMESIS_REAL_PROVIDER_URL`) |
| `pytest tests/test_real_provider.py` with `NEMESIS_REAL_PROVIDER_URL=http://127.0.0.1:8081/v1`, model `qwen3-1.7b` | **2 passed** (real connection test; real cycle completed: 2 model calls, 2,458 tokens, 62.6 s; real chat reply) |
| `vitest run` | **19 passed** (3 files) |
| `tsc -b && vite build` | success |
| `alembic check` after `0002_genesis_engine` | no drift; upgrade from 0001 with data, downgrade to 0001 and re-upgrade verified |
| Playwright (Chromium) against dev backend + Vite | Genesis Laboratory and Agent Management Center render real data; 0 console errors |
| `scripts/demo_orion.py` (real model, real backend & worker processes) | all steps ok (see below) |

**Mock disclosure:** tests that need model output use `MockTestAdapter` (kind `mock_test`). These verify
validation, persistence, limits and security only, and are labelled as mocks in their module docstrings.
They are **not** counted as real-model evidence. Adapter protocol tests use a local fake HTTP server.

## ORION C-63 live demonstration (real model)
Model: Qwen3-1.7B Q4_K_M (Apache-2.0) served by llama-cpp-python on 4 CPU threads, `json_object_schema`
structured output. Final run results (`docs/demo/orion_c63_report.json`):

| Step | Result |
|------|--------|
| Provider connection test | OK (real completion) |
| 1–5 create agent, world GENESIS C-63 / primary dimension, DNA v1, provider, objective | OK |
| 6 cycle 1 (NORMAL) | completed · 2 model calls · 2,737 tokens · 82.8 s wall |
| 7 plan | "Research industry trends and customer needs in AI photography", 3 steps; operations tried `web.research` (rejected as `unknown_capability`) |
| 7b missing capabilities | `web.research` recorded as a capability request (persisted) |
| 6 cycle 2 (EVOLUTION) | completed · 2 calls · 3,306 tokens · 88.4 s; plan used `memory.search` + `web.research` |
| 8 memories | 10 persisted (failure 3, goal 4, episodic 3; trust: system_observed 5, agent_claim 4, owner_provided 1) |
| 9 self-evaluation | both cycles self-evaluated as **failure** because web research is unavailable; 2 improvement proposals (`missing_tool`) |
| 10 backend restart | memories, requests, cycles and DNA identical before/after |
| 11–12 clone | ORION C-63 II, generation 1, DNA + 5 inherited memories, own identity/budget, autonomy off |
| 13 pause / resume | queued job cancelled; a running cycle was cancelled after its current model call |
| 14 emergency stop | running cycle cancelled, new work refused with `emergency_stop_active`, then released |

Honest observations:
- What the model produced was a plausible research plan, not business results: ORION cannot research,
  generate images or act externally, and said so. No company was created and no money was involved.
- A first demo run exposed a defect: the model filed a capability request named `capability.request`
  instead of `web.research`. It was fixed (validation + prompt wording, regression test) and the demo was re-run;
  both runs used the same model. The first run's agents remain in the dev database.
- In run 1 a self-evaluation claimed two requests where one was executed — evaluations are stored as
  `agent_claim`, never as facts.
- Cancellation takes effect at the next check (before each model call / between phases), i.e. after the
  in-flight model call finishes (up to ~60 s on this CPU).

## Implemented functionality (Phase 02 additions)
- **API**: providers (`/providers`, `/{id}`, `/{id}/test`, `/{id}/models`); catalogue (`/genesis/species|modes|capabilities|dna-schema`);
  per agent: `PATCH /agents/{id}`, `reasoning`, `metrics`, `budget` (GET/PUT), `dna` (GET/PUT, `history`, `export`, `import`, `copy-from/{src}`),
  `goals` (GET/POST, PATCH, `status`), `tasks` (+`decision`), `memories` (list/search/export/create/patch/delete),
  `capabilities` (+grant/revoke/execute), `capability-requests`, `improvement-proposals`, `cycles` (list/detail/run),
  `jobs`, `open-job`, `start|pause|resume|stop|suspend|archive`, `clone`, `lineage`, `location`, `migrations`,
  `conversations` (+messages), `messages`; `/worlds/{id}/agents`, `/dimensions/{id}/agents`; `/scheduler` (GET/PATCH);
  `/admin/emergency-stop/release`. Activity feed: `/events?agent_id=`.
- **Worker**: `python -m nemesis.worker [--once]` (`make worker`).
- **Database**: 33 tables (migration `0002_genesis_engine`).
- **Frontend**: Genesis Laboratory, Agent Management Center; Companies, Products, Social and GOD Mode remain *Planned*.

## What is NOT implemented
- No external capabilities: web research, image generation, file/code execution, payments, email — agents request them instead (Phase 03+).
- Approved tasks are recorded but not executed beyond the registered capabilities.
- No embeddings / vector search (PostgreSQL full-text search only).
- No streaming responses; owner chat is synchronous.
- Ollama adapter not verified against a real Ollama server (not installable in this environment).
- Docker Compose still unverified (no Docker daemon); the compose file does not yet include a worker or model service.
- Civilization/kingdom/company/product/lab/experiment/social tables remain schema-only.

## Known limitations
1. Small CPU models are slow (60–90 s per cycle) and their plans are shallow; invalid output fails the cycle (recorded).
2. Cancellation is cooperative between model calls; an in-flight HTTP call is not aborted.
3. Rate limiting in-memory per process; scheduler budgets are database-backed.
4. Provider `base_url` is admin-controlled and not allowlisted (see SECURITY_POLICY.md).
5. Readiness uses a hard-coded `EXPECTED_REVISION` (now `0002_genesis_engine`).
6. Frontend token in `sessionStorage`; no MFA / lockout (unchanged from Phase 01).
7. E2E browser checks are scripted manually, not part of `make test`.

## Unresolved bugs
None known. Bugs found and fixed during Phase 02 are listed in CHANGELOG.md (0.2.0 → Fixed).

## Dependencies
Unchanged runtime dependencies (no new Python or npm packages). The local model server is an optional external
tool: `llama-cpp-python[server]` 0.3.38 in a separate virtualenv, or Ollama.

## Readiness for Phase 03
Ready when the owner requests it. Inputs for Phase 03: the recorded capability requests (e.g. `web.research`),
an ADR on the sandbox technology, and the network-egress policy for capabilities.
