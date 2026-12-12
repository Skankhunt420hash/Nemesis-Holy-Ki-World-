# ADR 0004 — Genesis runtime: model adapters, cognitive cycle and scheduler

**Status:** accepted (Phase 02) · **Date:** 2026-12-12

## Context
Phase 02 needs agents that genuinely reason with a language model, without any mandatory paid
dependency, without fake fallbacks, and with hard limits on cost, time and side effects.

## Decisions
1. **Provider-independent adapters over plain HTTP** (`nemesis/brain/adapters.py`, stdlib `urllib`):
   `openai_compatible` (llama.cpp / llama-cpp-python, vLLM, LM Studio, LocalAI and hosted OpenAI-style
   APIs) and `ollama`. A `mock_test` adapter exists only when `NEMESIS_ENV=test` **and**
   `NEMESIS_ALLOW_MOCK_PROVIDER=true`; it is refused everywhere else. There is no "fallback brain":
   an agent without a working provider is reported as unable to reason (`no_ai_provider`).
2. **Structured output, strictly validated.** The model must return JSON matching a Pydantic schema
   (`AgentDecision`, `AgentEvaluation`, `PlanReview`, `ChatReply`). Three transport modes:
   `json_schema` (OpenAI style), `json_object_schema` (llama-cpp-python) and `prompt_only`.
   Grammar engines cannot compile `maxLength`/`pattern`, so these are dropped from the schema sent to
   the model; responses are still validated against the full schema (over-long strings are truncated
   with "…", other violations trigger a bounded retry with the error fed back, then the cycle fails).
   `<think>` blocks are stripped and never stored: no chain-of-thought is exposed.
3. **Bounded cognitive cycle** (`nemesis/cognition/engine.py`): observe → retrieve memories → objectives
   → capabilities → decide/plan (model) → optional plan review (DEEP THINKING) → execute registered
   capabilities → evaluate (model) → persist memories/requests/proposals → schedule next. Limits:
   model calls, operations, runtime, retries, per-agent and global daily budgets. Each phase commits
   separately; no database lock is held while the model runs. Cancellation is checked before every
   model call and between phases (owner pause/stop, archive, emergency stop, lost lease).
4. **Model output is untrusted data.** Its only effect is through the capability registry
   (8 internal capabilities scoped to the agent itself). Unknown capability names are recorded as
   capability requests, never executed. Memories written from model claims are stored with trust
   `agent_claim`; only system-observed facts get `system_observed`.
5. **Persistent scheduler in PostgreSQL** (`nemesis/scheduler`): `scheduler_jobs` with leases claimed by
   `FOR UPDATE SKIP LOCKED`, a partial unique index guaranteeing at most one open job per agent, lease
   heartbeat thread during a cycle, expired-lease recovery (re-queue or fail after `max_attempts`).
   Workers are separate processes (`python -m nemesis.worker`). Autonomy requires the global switch
   **and** the per-agent flag; both default to off.
6. **Performance modes change limits only** (calls, operations, runtime, frequency, priority, plan review,
   evolution focus). No speed-up beyond the configured model is claimed.

## Consequences
- Works fully offline with a local model (verified with Qwen3-1.7B Q4_K_M via llama-cpp-python on CPU).
- Small local models produce more invalid outputs; the system fails such cycles safely and records them.
- Cycles are slow on CPU (tens of seconds per model call); budgets and modes keep cost predictable.
- No vector database yet: memory retrieval uses PostgreSQL full-text search plus importance/recency.
  Semantic embeddings are deferred (ADR to follow when introduced).
