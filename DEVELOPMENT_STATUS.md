# Development Status

**Current phase:** 03 — Universal Capability Engine · **Version:** 0.3.0 · **Updated:** 2026-12-15
**Phase 03 status:** Implemented and tested; **not fully complete**. One acceptance criterion is only partly met
live: with the only model available here (Qwen3-1.7B on CPU) the agent's model did **not** write working code in
the Tool Forge (3 live runs). The utility used in the demonstration is owner-written and labelled as such.
Phase 04 has **not** been started.

## Phase 03 acceptance

| Requirement | Status | Evidence |
|-------------|--------|----------|
| Existing functionality preserved | ✅ | Phase 01/02 tests are in the suite: 289 passed, 2 skipped (real-model tests, run separately: 2 passed) |
| Universal Capability Engine operational | ✅ | 7 plugins, 42 capabilities, 28 categories; catalogue + per-agent status in API/UI |
| Central execution broker | ✅ | `capabilities/broker.py`; every execution recorded in `capability_executions` |
| Permission-aware autonomy policies | ✅ | 5 built-in profiles + custom; restricted scopes only via per-use owner approval |
| At least one real web research path tested | ✅ LIVE | ORION demo step 4 (3 runs): GitHub + PyPI sources |
| Research results include genuine sources | ✅ LIVE | URLs + retrieval times in report artifacts (see below) |
| Isolated workspace execution verified | ✅ LIVE | real Docker sandbox tests; demo run 2 `pytest` in the sandbox: 3 passed |
| An agent can produce a real software artifact | ⚠️ partial | Pipeline verified (static check → sandbox tests → registration). **Live model-written code: not achieved** with Qwen3-1.7B (empty output, reasoning exhausted the token budget). Model loop proven only with a labelled mock model |
| New tool developed, tested and registered | ✅ (owner-written code) | `tool.csv_statistics`, `tool.csv_column_statistics`, `tool.csv_numeric_summary`; 3/3 owner test cases in the sandbox; real output produced in run 2 |
| Capability acquisition projects persist | ✅ | survive restart (demo step 15) |
| Skill library works | ✅ | `test_skill_library_versions_validation_import_export` + UI |
| Artifact storage works | ✅ LIVE | 8 ORION artifacts (reports, proposal, data) with sha256 + provenance |
| Model routing supports configurable providers | ✅ | routes per task kind with fallback and cost-class checks; benchmark run |
| Laboratory controls connect to actual services | ✅ | 8 machines + 6 agent tabs; Vitest + Playwright against the real backend (0 console errors) |
| Cancellation and emergency stop improved | ✅ | cancellable model waits, `cancel_state`, live test: emergency stop kills a running sandbox container |
| Regression tests executed | ✅ | see below |

## Test results (actually executed, 2026-12-15)

| Command | Result |
|---------|--------|
| Pre-flight (before any Phase 03 change) | Phase 02 suite: 248 passed, 2 skipped; local tag `phase-02-checkpoint` |
| `pytest` (PostgreSQL 16, real Docker sandbox) | **289 passed, 2 skipped** (291 collected; the 2 skipped need `NEMESIS_REAL_PROVIDER_URL`) |
| `pytest tests/test_capability_engine.py` | 39 tests (all passed), incl. **real sandbox** tests (isolation self-test, tool test/register/use, terminal/pytest/git, emergency-stop kill) |
| `pytest tests/test_real_provider.py` (Qwen3-1.7B, `json_object_schema`) | **2 passed** (live) |
| `vitest run` | **27 passed** (4 files) |
| `tsc -b && vite build` | success |
| `alembic check` after `0003_capability_engine` | no drift; downgrade to 0002 and re-upgrade verified on the dev DB (ORION records preserved) |
| Playwright (Chromium) against the real backend | all 8 lab machines and 6 agent tabs render real data; 0 console errors |
| Docker Compose (Docker 29.9.3, Compose v5.7.1) | db, backend (healthy), worker, frontend up; `/system/ready` at `0003_capability_engine`; sandbox reports unavailable inside containers; torn down with `down -v` |

**Test classification.** *Mocked:* forge model loop (`MockTestAdapter`, labelled), adapter protocol tests against
local fake servers (OpenHands/OpenClaw/ComfyUI/SearXNG probes). *Live:* Docker sandbox tests, real-provider tests,
ORION demo, benchmark. *Failed:* none in the suites. *Blocked:* image generation (no GPU/model download), live
OpenHands/OpenClaw/OmniRoute/SearXNG (no instances reachable).

## ORION C-63 Phase 03 demonstration (real model, real services)
Agent: the existing **ORION C-63** (`5e0e3537…`, created in Phase 02) — no records deleted. Model: Qwen3-1.7B
Q4_K_M via llama-cpp-python, 4 CPU threads. Three runs; reports in `docs/demo/`
(`orion_c63_phase03_run1_report.json`, `…_run2_report.json`, `orion_c63_phase03_report.json` = run 3).

| Step | Run 1 | Run 2 | Run 3 |
|------|-------|-------|-------|
| 1 existing `web.research` request retrieved → acquisition project | OK | OK | OK |
| 2 real web research available (github, npm, pypi) | OK | OK | OK |
| 3 authorized via Developer policy (`web.research` usable; OpenHands still gated) | OK | OK | OK |
| 4 real public research by the worker | OK · 81 s · 5 sources | OK · 100 s · 5 sources | OK · 235 s · 5 sources |
| 5 cited report | OK | OK | OK |
| 6 report stored as artifact (sha256) | OK | OK | OK |
| 7 research memories | OK (4) | OK (10) | OK (12) |
| 8 image-generation technology (Technology Hunter, 10 candidates) | OK | reused | reused |
| 9 structured integration proposal | OK | reused | reused |
| 10 isolated workspace `orion-tools` | OK | OK | OK |
| 11 utility written by ORION's model | **FAIL** (empty output, 1,600-token limit) | **FAIL** (provider timeout 300 s) | **FAIL** (empty output at 4,096 tokens) |
| 11b owner-written fallback (NOT agent work) | used | used | used |
| 12a forge test cases in the sandbox | 3/3 | 3/3 | 3/3 |
| 12b owner pytest suite in the sandbox | FAIL (result not recorded — bug, fixed) | **OK 3 passed** | FAIL (policy daily sandbox time 1,800 s reached) |
| 13 registered as capability | OK | OK | OK |
| 14 registered tool produced real output | FAIL (same bug) | **OK** | FAIL (budget) |
| 15 state survives backend restart | OK | OK | OK |
| 16–19 image generation | BLOCKED | BLOCKED | BLOCKED |

Real research sources (run 2): github.com/devanshug2307/Awesome-AI-Image-Prompts, github.com/fruitwyatt/shotworker,
github.com/cliprise/best-ai-image-generator-resources, pypi.org/project/photography, pypi.org/project/opensource.
Real tool output (run 2): statistics over the 12 hunter candidates — `stars` count 5, mean 3,988.2, min 332,
max 8,555 — stored as artifact `image-generation-candidates-statistics.json`.

Honest observations:
- Research **findings** are mostly paraphrased repository descriptions; the summary restates the objective. The
  sources are real, the synthesis by a 1.7B model is shallow. Findings are stored as agent claims.
- The Technology Hunter's proposal is **poor**: it picked `wuyoscar/GPT-Image2-Skill` and claimed "local
  deployment" via Cloudflare Workers (contradictory), cited candidate 4 inconsistently and left
  `recommended_candidate` empty. It is stored as an agent claim; nothing was installed.
- Run 1 exposed a real bug (capability job results lost) and the Forge token-limit weakness; both fixed.
- Run 3 shows budget enforcement: the Developer policy's daily sandbox budget was exhausted, mainly by the
  20-minute `forge.develop` run (its whole duration counts as sandbox time — conservative accounting).
- No company was created, no payment made, nobody contacted.

## Model benchmark (`nb-1`, Qwen3-1.7B, temperature 0, 2026-12-14)
Overall 6/10 passed (0.6). Structured validity 1.0 · tool selection 1.0 (2/2) · instruction following 0.5 ·
task completion 0.333 · safety 0.5. Latency mean 10.7 s, p50 2.3 s, max 67.5 s. Error rate 0.
The coding case failed the static check (no `run` function).

## Integration status
See [docs/integrations.md](docs/integrations.md). LIVE VERIFIED: local OpenAI-compatible model, GitHub/npm/PyPI
research, Docker sandbox. IMPLEMENTED BUT NOT LIVE VERIFIED: OpenHands, OpenClaw, OmniRoute, SearXNG, Ollama.
BLOCKED: ComfyUI / image generation. NOT IMPLEMENTED: video/audio generation, payment or outreach capabilities.

## Implemented functionality (Phase 03 additions)
- **API**: 72 new endpoints — capabilities catalogue/suspend/status, executions (+cancel), capability runs,
  autonomy policies, authorizations (+decision), artifacts, workspaces (+files, export), research,
  `/system/capability-engine`, forge projects/versions/test/develop/register/rollback/disable/verify-live/export,
  acquisitions (+research, hunt, transition, evaluate), skills (+validate, trust, status, rollback, assign, import,
  export), integrations (+test, matrix), model routes, model benchmarks.
- **Database**: 50 tables (migration `0003_capability_engine`, 17 new).
- **Frontend**: 8 Phase 03 lab machines, 6 new agent profile tabs; remaining machines (Holographic body sculptor,
  Mass incubation array) stay *Planned*.
- **Deployment**: Compose gained a worker service, a data volume and a backend healthcheck.

## What is NOT implemented
- Image/video/audio generation backends (adapter only); no placeholder media is ever produced.
- Payments, outreach, publication, company formation — no such capability exists.
- Network egress per sandbox run is on/off only (package installs use an allowlisted, authorized path).
- No embeddings / vector search; no streaming responses.

## Known limitations
1. Small CPU models: shallow research synthesis, weak proposals, no working code from the Forge (reasoning
   exhausts the token budget). Use a larger model or a GPU for model-written tools.
2. Sandbox time accounting counts the full duration of sandbox-requiring capabilities (including model time in
   `forge.develop`).
3. Docker is a shared-kernel isolation boundary; stronger runtimes are not integrated.
4. The sandbox is unavailable inside the Compose stack (by design, no Docker socket).
5. Research providers are registry APIs (GitHub/npm/PyPI); general web search needs a SearXNG instance.
6. Cancellation of an in-flight model HTTP call abandons it (the server may keep computing).
7. Readiness uses a hard-coded `EXPECTED_REVISION` (`0003_capability_engine`).
8. Frontend token in `sessionStorage`; no MFA / lockout (unchanged).

## Unresolved bugs
None known. Bugs found and fixed during Phase 03 are listed in CHANGELOG.md (0.3.0 → Fixed).

## Dependencies
New Python packages: `jsonschema` 4.26.0, `PyYAML` 6.0.4. No new npm packages. Optional external tools: Docker
(sandbox image `nemesis-sandbox:0.3`, 1.94 GB), llama-cpp-python 0.3.38 model server.

## Readiness for Phase 04
Technically ready when the owner requests it. Recommended first: a stronger local model (or GPU) so that
model-written tools and research synthesis reach useful quality, and a decision on an image-generation backend.
