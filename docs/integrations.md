# External integrations — Phase 03

All integrations are **optional**, **disabled by default** and configured by the owner (Laboratory →
*API Connector*, or `POST /api/v1/integrations`). NEMESIS never simulates an integration: an integration
is only **LIVE VERIFIED** after a real, kind-specific probe succeeded against a real endpoint
(`POST /api/v1/integrations/{id}/test`). Changing the endpoint resets the verification.
API keys are never stored in the database: an integration names an environment variable
(`NEMESIS_INTEGRATION_<NAME>_KEY`) that holds the key on the server.

## Verification status (actual, 2026-12-14)

| Integration | Status | Evidence / reason |
|-------------|--------|-------------------|
| Local model via OpenAI-compatible API (llama-cpp-python 0.3.38, Qwen3-1.7B Q4_K_M) | **LIVE VERIFIED** | real-provider tests, benchmark `nb-1`, ORION demos |
| Public web research: GitHub search API, npm registry search, PyPI JSON API | **LIVE VERIFIED** | ORION Phase 03 demo steps 4–8 (real sources with URLs and retrieval times) |
| Docker sandbox (`nemesis-sandbox:0.3`, Docker 29.9.3) | **LIVE VERIFIED** | `tests/test_capability_engine.py` sandbox tests (not mocked), Tool Forge, `code.run_tests` in the demo |
| SearXNG (meta search) | IMPLEMENTED BUT NOT LIVE VERIFIED | adapter + probe exist; no instance here, and the search engines it queries are blocked by this environment's network policy |
| OpenHands agent-server (major version 1) | IMPLEMENTED BUT NOT LIVE VERIFIED | REST adapter written against the upstream 1.70.x source; no server available (needs Docker + a capable LLM). Restricted: every task needs per-use owner authorization |
| OpenClaw gateway (`/tools/invoke`, SKILL.md import) | IMPLEMENTED BUT NOT LIVE VERIFIED | adapter + skill import (tested with local SKILL.md files); no gateway available; docs.openclaw.ai is blocked here. Dangerous tools are refused client-side; imported skills are `untrusted` |
| OmniRoute (OpenAI-compatible gateway) | IMPLEMENTED BUT NOT LIVE VERIFIED | provider kind `omniroute`; treated as **paid/unknown cost** unless the owner classifies it `local`/`free_tier`; no instance here |
| ComfyUI (image generation) | BLOCKED | adapter + `media.generate_image` exist; no GPU and model downloads (huggingface.co) are blocked here, so no image was generated |
| Ollama | IMPLEMENTED BUT NOT LIVE VERIFIED | unchanged since Phase 02 (only tested against a fake HTTP server) |

“IMPLEMENTED” means code + automated tests against local fake servers. It is **not** evidence that the
product works with NEMESIS.

## Free / local operating options

| Need | Free local option | Hardware (minimum, measured or vendor guidance) |
|------|-------------------|-----------------------------------------------|
| Language model | llama-cpp-python server or Ollama with Qwen3-1.7B / 4B (Apache-2.0) | 1.7B Q4: ~1.5 GB RAM, 4 CPU threads → 10–60 s per call (measured). Larger models need more RAM / a GPU |
| Web research | built-in GitHub / npm / PyPI providers (no key); optional self-hosted SearXNG | none |
| Sandbox | Docker Engine ≥ 24 on the host running backend + worker | 1 CPU / 512 MB per sandbox run (configurable) |
| Image generation | ComfyUI + an SD 1.5 / SDXL checkpoint | NVIDIA GPU ≥ 6 GB VRAM recommended (CPU works but takes minutes per image) |
| Coding agent | OpenHands agent-server | Docker + a strong coding model (small local models perform poorly) |

No paid service is required. Paid providers and unknown-cost routes are blocked unless
`NEMESIS_PAID_SERVICES_ENABLED=true`.

## Setup

### Web research
```
NEMESIS_WEB_RESEARCH_ENABLED=true
NEMESIS_RESEARCH_PROVIDERS=github,npm,pypi          # add searxng after configuring an instance
NEMESIS_RESEARCH_GITHUB_TOKEN_ENV=                  # optional: name of an env var holding a GitHub token (rate limits)
```
Requests go through `nemesis/research/netguard.py`: http(s) only, no credentials in URLs, DNS resolution
checked against private / loopback / link-local / metadata ranges on every redirect, robots.txt honoured,
per-host interval, size and time limits, per-agent daily request budget, optional allow/deny lists.

### Sandbox
```
make sandbox-image                 # docker build -t nemesis-sandbox:0.3 infra/sandbox
NEMESIS_SANDBOX_ENABLED=true
```
Each run: `--network none` (unless a package install was authorized), read-only root, non-root user
10001, `--cap-drop ALL`, `no-new-privileges`, pids/memory/CPU limits, tmpfs `/tmp`, only the agent's own
workspace mounted at `/workspace`, hard timeout + `docker kill`. If Docker is missing, sandbox
capabilities are **unavailable** — there is no host fallback. The Compose stack deliberately runs with the
sandbox disabled (no Docker socket inside containers).

### SearXNG
Run SearXNG with `search.formats: [html, json]`, then add an integration of kind `searxng` with its base
URL, press *Test*, enable it, and add `searxng` to `NEMESIS_RESEARCH_PROVIDERS`.

### OpenHands
Start the agent-server (see the OpenHands docs) and set `OH_SESSION_API_KEYS`. Add an integration of kind
`openhands`, key env var e.g. `NEMESIS_INTEGRATION_OPENHANDS_KEY`, and config
`{"llm_model": "...", "llm_base_url": "...", "working_dir": "/workspace"}`. Probe: `GET /server_info`
(major version 1 required). `openhands.submit_task` is restricted (`external.execution`): every call
needs an owner approval for exactly that task.

### OpenClaw
Add an integration of kind `openclaw` (gateway URL, token env var). Probe is a `dryRun` invocation.
`openclaw.invoke_tool` is restricted; tools such as `exec`, `shell`, `fs_write`, `browser`, `process`
are refused before any request is sent. Skills: import a `SKILL.md` in *Skill Injector*; it stays
`untrusted` until the owner marks it reviewed, and is shown to models only as data.

### OmniRoute
Add a provider of kind `omniroute` (default `http://localhost:20128/v1`). Its `cost_class` defaults to
`unknown`, which is treated like paid. Set `cost_class` to `local` or `free_tier` only if you know every
routed model is free; paid fallback stays off.

### ComfyUI
Add an integration of kind `comfyui` with config `{"workflow": <API-format workflow JSON>,
"prompt_node": "<node id of the positive prompt>"}`. `media.generate_image` submits the workflow, polls
`/history`, downloads real outputs via `/view` and stores them as image artifacts. No placeholder images
are ever produced.

## Troubleshooting
- *Capability shows “unavailable”*: the catalogue (`Invention Engine`) shows the reason, e.g.
  “Sandbox execution is disabled” or “no live-verified comfyui integration”.
- *Integration test fails*: the response's `last_error` is the real error (HTTP status, connection refused,
  wrong API shape). Private addresses are allowed for owner-configured integrations, never for agent web fetches.
- *Model writes no code in the Tool Forge*: reasoning models spend tokens on `<think>`; raise
  `NEMESIS_FORGE_MAX_OUTPUT_TOKENS` (default 4096). The version notes say when the output was empty.
- *Structured output errors with llama-cpp-python*: use `structured_output = json_object_schema`
  (`json_schema` is rejected by its server).
