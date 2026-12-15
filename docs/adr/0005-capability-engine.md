# ADR 0005 — Universal Capability Engine: broker, autonomy policies, sandbox and acquisition

**Status:** accepted (Phase 03) · **Date:** 2026-12-14

## Context
Phase 02 agents could only plan; anything external (research, code, images) became a capability request.
Phase 03 must let agents use and acquire real capabilities without giving them more power than the owner
granted, without paid dependencies and without ever faking a result.

## Decisions
1. **One central broker** (`nemesis/capabilities/broker.py`). Every capability call — cognitive cycle,
   skill workflow, owner manual run, worker job — goes through `broker.invoke`: registry resolve →
   admin suspension → real availability → emergency stop / agent state → cancellation → permission →
   restricted-scope authorization → daily limits → execution → output validation → `CapabilityExecution`
   row + `AuditLog` + `SystemEvent`. Inline handlers run in a savepoint; slow (isolated) handlers run in a
   thread with their own session, a hard timeout and a cancel predicate.
2. **Typed plugins, open categories.** Capabilities are `CapabilityDefinition`s (Pydantic input model,
   JSON output schema, category, risk, cost, network/sandbox needs, timeout, licence, provenance) grouped
   in plugins (`catalog.load_plugins`). The catalogue is mirrored to `capability_definitions` so the UI and
   forged tools share one view. Unknown names never execute: they become capability requests and, from
   Phase 03, acquisition projects (deduplicated by normalised name).
3. **Permissions come from autonomy policies or explicit grants**, never from the model. Built-in profiles:
   Observer, Researcher, Developer, Entrepreneur, Scientist and Custom. Restricted scopes (real financial
   transactions, paid providers, private customer data, commercial releases, new confidential resources,
   unreviewed dependency installation, production infrastructure, security policy changes, execution on an
   external agent/tool service) can never be placed in a policy: each use needs an owner approval bound to exactly that agent, capability and arguments, and is
   single-use. Agents have no capability that changes policies, grants or their own permissions.
4. **Docker sandbox, no host fallback.** Code runs only in `nemesis-sandbox` containers (no network,
   read-only root, non-root, all capabilities dropped, resource limits, timeouts, only the agent's own
   workspace mounted). If Docker is absent the capability is *unavailable*. Rejected alternatives:
   in-process `exec` (no isolation), subprocess on the host (shares the host), gVisor/Firecracker
   (not installable here; can replace the runtime later behind the same interface).
5. **Web research without paid search APIs.** Built-in providers use public registry APIs (GitHub,
   npm, PyPI); SearXNG is optional. Fetches pass a network guard (SSRF/DNS-rebinding checks per redirect,
   robots.txt, rate and size limits). Retrieved text is always passed to models inside an
   `untrusted` data block; findings are stored as agent claims with source ids, never as verified facts.
6. **Tool Forge.** New tools are Python modules restricted by a static AST check (import allowlist, no
   dunders, no eval/exec/open/getattr), tested in the sandbox against **owner-written** test cases and
   output-schema validation, versioned with rollback, and registered as `tool.<slug>` capabilities only
   after passing. Model-written and owner-written versions are recorded as such.
7. **Model routing and cost classes.** Task kinds (planning, coding, research, …) can be routed to
   specific provider/model pairs with fallback. Every provider has a cost class (local, free_tier, paid,
   unknown); unknown and paid are blocked unless paid services are enabled.
8. **Cancellation.** Model calls run in a cancellable wait (polled every second). If an upstream HTTP call
   cannot be aborted it is abandoned: no further tool action happens and the job reports
   `abandoned_upstream_model_call`.

## Consequences
- Every effect of an agent is attributable to a broker execution row.
- External products (OpenHands, OpenClaw, ComfyUI, OmniRoute) are adapters behind owner configuration and
  restricted scopes; none of them is required.
- The Compose stack runs without the sandbox; sandbox use requires backend + worker on a Docker host.
- Small local models limit quality (shallow research synthesis, weak code generation); the system records
  this honestly instead of compensating with templates.
