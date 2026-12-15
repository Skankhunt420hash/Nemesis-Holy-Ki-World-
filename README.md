# NEMESIS HOLY AGENT WORLD

An autonomous AI civilization and commercial innovation platform with a persistent,
explorable multiverse as its primary interface. **Current state: Phase 03 of 22 —
Universal Capability Engine.** See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md)
for exactly what works today; most of the vision in the
[constitution](PROJECT_CONSTITUTION.md) is not built yet.

## What works now
- Authenticated, role-based API (FastAPI + PostgreSQL) with audit logs and system events.
- World records with validated configuration, dimensions with coordinates, and portal connections.
- **Genesis Engine (Phase 02):** create intelligent agents (or ordinary simulated creatures) with identity,
  versioned Digital DNA, goals, memory and budgets; connect them to a **real language model** (local
  llama.cpp / Ollama / any OpenAI-compatible endpoint); run bounded cognitive cycles that plan, use 8
  internal capabilities, record missing capabilities, evaluate themselves and propose improvements;
  talk to agents; clone them; move them between worlds; pause, stop and emergency-stop everything.
- **Universal Capability Engine (Phase 03):** every capability call goes through one broker with autonomy
  policies (Observer, Researcher, Developer, Entrepreneur, Scientist, Custom) and per-use owner approval for
  restricted actions; **real public web research** with cited sources (GitHub, npm, PyPI; optional SearXNG);
  per-agent workspaces and a **Docker sandbox** for terminal/code/tests/git; artifact storage; a **Tool Forge**
  that tests tools in the sandbox before registering them; capability acquisition with a Technology Hunter;
  a versioned skill library (OpenClaw `SKILL.md` import); per-task model routing and a benchmark; optional
  adapters for OpenHands, OpenClaw, ComfyUI, SearXNG and OmniRoute (disabled by default, not live verified —
  see [docs/integrations.md](docs/integrations.md)).
- Web interface: Command Center, **Genesis Laboratory** (incl. Tool Fabricator, Technology Scanner, API
  Connector, Research Reactor, Neural Architect, Invention Engine, Universal Archive, Skill Injector),
  **Agent Management Center**, Multiverse, World Builder.

What agents **cannot** do yet: generate images (no image backend verified), spend money, contact people, or act
on external services without owner approval. Web research and the sandbox are **off by default**
(`NEMESIS_WEB_RESEARCH_ENABLED`, `NEMESIS_SANDBOX_ENABLED`).

## Requirements
- Python 3.12+ (tested on 3.13), Node.js 22+, PostgreSQL 16.
- Docker: optional for running the stack (Compose verified with Docker 29); **required on the backend/worker
  host for the code sandbox** (`make sandbox-image`).

## Quick start (local)
```bash
# 1. Database (example for a local PostgreSQL; choose your own password)
sudo -u postgres psql -c "CREATE ROLE nemesis LOGIN PASSWORD 'choose-a-password';"
sudo -u postgres psql -c "CREATE DATABASE nemesis OWNER nemesis;"
sudo -u postgres psql -c "CREATE DATABASE nemesis_test OWNER nemesis;"   # disposable, for tests

# 2. Configuration
cp .env.example .env
#   set NEMESIS_SECRET_KEY (python3 -c "import secrets; print(secrets.token_urlsafe(48))"),
#   the DB password in NEMESIS_DATABASE_URL / NEMESIS_TEST_DATABASE_URL, and POSTGRES_PASSWORD

# 3. Install, migrate, create the owner account
make install
make migrate
set -a; . ./.env; set +a
(cd backend && .venv/bin/python -m nemesis.cli create-user --username elij --role owner)
make seed            # optional: GENESIS C-63 development fixture

# 4. Run (three terminals)
make backend         # http://localhost:8000  (API docs: /api/docs)
make worker          # scheduler worker: executes agent cognitive cycles
make frontend        # http://localhost:5173
```

## Local AI model (free, no API key)
Agents only think when a real model is configured. Any of these works; nothing paid is required.

**Option A — llama-cpp-python (OpenAI-compatible server, CPU is fine)**
```bash
python3 -m venv ~/nemesis-llm && ~/nemesis-llm/bin/pip install "llama-cpp-python[server]"
# Download a GGUF model, e.g. Qwen3-1.7B-Q4_K_M.gguf (Apache-2.0, ~1.1 GB) from the model publisher.
~/nemesis-llm/bin/python -m llama_cpp.server --model /path/Qwen3-1.7B-Q4_K_M.gguf \
    --model_alias qwen3-1.7b --host 127.0.0.1 --port 8081 --n_ctx 8192
```
Genesis Laboratory → Neural Brain Console → add provider: kind *OpenAI-compatible*, base URL
`http://127.0.0.1:8081/v1`, model `qwen3-1.7b`, structured output **json_object + schema** → *Test connection*.

**Option B — Ollama**
```bash
ollama pull qwen3:1.7b     # or llama3.2:3b, qwen2.5:7b ...
```
Provider: kind *Ollama*, base URL `http://127.0.0.1:11434`, model `qwen3:1.7b`, structured output *json_schema*.

**Option C — another OpenAI-compatible server** (vLLM, LM Studio, LocalAI) with structured output
*json_schema*. Hosted APIs work too, but providers marked *paid* stay blocked unless
`NEMESIS_PAID_SERVICES_ENABLED=true`; put the key in an env var named `NEMESIS_PROVIDER_<NAME>` and
reference that name (keys are never stored in the database).

Then create an agent in the Genesis Tank, assign the provider, and press **Run one cycle** in the Agent
Management Center (the worker must be running). Larger models give better plans; tiny models more
often produce invalid output, which the engine records as a failed cycle instead of inventing results.

Real end-to-end demo (needs a running model and an owner account):
```bash
NEMESIS_DEMO_USERNAME=... NEMESIS_DEMO_PASSWORD=... NEMESIS_DEMO_LLM_URL=http://127.0.0.1:8081/v1 \
NEMESIS_DEMO_LLM_MODEL=qwen3-1.7b NEMESIS_DEMO_LLM_STRUCTURED=json_object_schema make demo-orion
```

Phase 03 demo (reuses the existing ORION C-63 agent; enables web research + sandbox for its own processes):
```bash
make sandbox-image
NEMESIS_DEMO_USERNAME=... NEMESIS_DEMO_PASSWORD=... NEMESIS_DEMO_PROVIDER_TIMEOUT=900 make demo-orion-phase03
```
Model benchmark: `cd backend && PYTHONPATH=. .venv/bin/python scripts/run_benchmark.py <provider-name> [model]`
(or Laboratory → Neural Architect).

## Tests
```bash
make test            # backend pytest (uses NEMESIS_TEST_DATABASE_URL — it is wiped!) + frontend vitest + build
```
Tests that use the `mock_test` provider verify plumbing only and are labelled as such. Real-model tests
run when `NEMESIS_REAL_PROVIDER_URL` (and `_MODEL`, `_KIND`, `_STRUCTURED`) are set; otherwise they are skipped.

## Docker
```bash
cp .env.example .env   # set NEMESIS_SECRET_KEY and POSTGRES_PASSWORD
docker compose up --build      # db, backend, worker, frontend (sandbox disabled inside containers)
docker compose exec backend python -m nemesis.cli create-user --username elij --role owner
# UI: http://localhost:8080
```

## Documentation
[Constitution](PROJECT_CONSTITUTION.md) · [Roadmap](MASTER_ROADMAP.md) ·
[Architecture](ARCHITECTURE.md) · [Status](DEVELOPMENT_STATUS.md) ·
[Security](SECURITY_POLICY.md) · [Changelog](CHANGELOG.md) · [Integrations](docs/integrations.md) · [ADRs](docs/adr/)
