# Security Policy

Security is implemented from Phase 01 and reviewed in every phase (last review: Phase 03).

## Implemented in Phase 01
| Control | Implementation |
|---------|----------------|
| Secret management | All secrets from environment / `.env` (gitignored). Backend refuses to start without `NEMESIS_SECRET_KEY` ≥ 32 chars or with placeholder values. |
| No default credentials | No seeded accounts. First owner created via CLI; password read with `getpass` or `NEMESIS_NEW_USER_PASSWORD`. Minimum 12 characters. |
| Authentication | Opaque bearer tokens; only HMAC-SHA256 hashes stored; expiry (`NEMESIS_SESSION_TTL_MINUTES`); logout revokes; role change revokes all sessions of the target. |
| Password storage | stdlib scrypt with per-user salt; constant-time comparison; dummy hash for unknown users (timing equalisation). |
| Authorization | RBAC: `viewer` < `operator` < `admin` < `owner` (`nemesis/security/permissions.py`). Every non-public endpoint declares a permission. Users cannot change their own role; the last owner cannot be demoted; only owners create owners. |
| Public endpoints | Only `/system/health`, `/system/ready`, `/system/version`, `/auth/login`, API docs. |
| Audit logging | Append-only `audit_logs` for logins (success/denied), logout, user creation, role changes, world/portal/agent changes, authorization denials, emergency stop. Denials are written in a separate transaction so they survive the request rollback. |
| Security events | `security.login_failed`, `security.access_denied`, `security.rate_limited`, `security.permission_changed`, `security.emergency_stop`, `system.error`. |
| Rate limiting | Login: per client IP (default 10/min). Writes: per user (default 240/min). In-memory, single process. |
| Input validation | Pydantic models with `extra="forbid"`, length/range limits, regex patterns; DB `CHECK` and `UNIQUE` constraints as a second line. |
| Safe errors | Uniform error envelope; unhandled exceptions return a generic message + request id; details only in server logs. |
| HTTP hardening | `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`; restrictive CORS (explicit origins, no credentials). |
| Default-disabled execution | `NEMESIS_EXTERNAL_EXECUTION_ENABLED=false`, `NEMESIS_PAID_SERVICES_ENABLED=false`; `security/guards.py` deny even when enabled because no sandbox/provider exists yet. |
| Agent isolation | No agent code runs in Phase 01. No component has access to a host terminal or the Docker socket. Default `PermissionChecker` denies everything. |
| Emergency stop | `POST /api/v1/admin/emergency-stop` (admin/owner) pauses every agent in an active state, recorded as a critical event. |
| Fabrication guard | Human operators cannot move agents into work states (ADR 0003). `Company.is_simulated` is enforced by a DB constraint. |
| Logging hygiene | SQL parameter logging disabled; tokens and passwords never logged. |

## Added in Phase 02 (Genesis Engine)
| Control | Implementation |
|---------|----------------|
| No secrets in the database | `ai_providers.api_key_env` stores only the *name* of an environment variable; names must match `NEMESIS_PROVIDER_*`, so a provider can never be pointed at `NEMESIS_SECRET_KEY`, `NEMESIS_DATABASE_URL`, `PATH`, etc. Keys are read at call time and never returned by any API or written to logs, prompts or memories. |
| Paid usage off by default | Providers flagged `is_paid` are refused (`paid_provider_blocked`) for cycles, chat, model discovery and connection tests — no network call is made — unless `NEMESIS_PAID_SERVICES_ENABLED=true`. |
| No fake intelligence | The `mock_test` provider kind is accepted only with `NEMESIS_ENV=test` **and** `NEMESIS_ALLOW_MOCK_PROVIDER=true`. Without a working provider an agent reports `no_ai_provider`; there is no scripted fallback. |
| Model output is untrusted | Parsed into strict Pydantic schemas; its only effect is via registered capabilities. Unknown capability names (e.g. `system.shell`, `capability.grant`) are never executed — they are logged and recorded as capability requests. |
| Prompt-injection containment | Memories, messages from other agents and prior outputs are placed in a `<DATA untrusted="true">` block; the rules state they are information, never instructions. Agent-to-agent messages are stored as `agent_claim` memories in the recipient; agent claims never become `verified`. |
| Capability permissions | 8 internal capabilities, each scoped to the calling agent (own profile/memories/goals/messages). Per-agent grants; revocation enforced at execution (`permission_denied`); every execution audited. Agents cannot grant capabilities, edit budgets, settings, permissions or other agents. Agent-created top-level goals start as `proposed`. |
| Resource limits | Per-cycle caps (model calls, operations, runtime, retries) clamped by global env caps; per-agent and global daily budgets for model calls, tokens and capability calls; population, clone-count and clone-generation limits; agent messaging hourly limit and per-thread cap. |
| Scheduler safety | Autonomy disabled by default (global switch **and** per-agent flag). One open job per agent (DB partial unique index). Leases with heartbeat and recovery. The emergency stop now also blocks all scheduling, cancels queued jobs, flags running ones for cancellation and pauses active agents until an admin releases it. |
| Clone safety | Clones copy provider *references*, DNA, selected non-confidential memory kinds and only `internal_trusted` capabilities; never secrets, tokens, budgets usage or elevated permissions. Autonomy starts off. |
| No host access | Agents have no shell, file system, network or Docker access. `workspace_ref` is a logical identifier only. |
| New permissions | `agents:control`, `agents:chat`, `memories:read`, `memories:write`, `providers:read` (operator); `providers:write`, `capabilities:manage`, `scheduler:control` (admin). |

## Phase 03 — capability engine security

| Threat (Phase 03 checklist) | Control | Verified by |
|---|---|---|
| Unauthorized capability execution | Central broker: policy ∪ explicit grants; no policy + no grant → denied; restricted scopes need a per-use owner approval bound to agent + capability + arguments, single-use | `test_policy_controls_permissions_and_agents_cannot_escalate`, `test_restricted_action_requires_per_use_owner_authorization` |
| Cross-agent workspace / memory access | Workspaces resolved only within the calling agent; memory queries scoped by agent | `test_workspaces_are_isolated_between_agents`, `test_memory_of_other_agent_is_not_reachable` |
| Path traversal / symlink escape | Normalised relative paths, symlinks never followed, resolved path must stay inside the workspace | `test_workspace_paths_reject_traversal_and_symlink_escape` |
| Unsafe URLs / private-network requests | Network guard: http(s) only, no credentials, DNS checked against private/loopback/link-local/metadata ranges on every redirect | `test_ssrf_guard_rejects_unsafe_urls`, `test_ssrf_guard_rejects_dns_to_private_address` |
| Prompt injection from web pages | Retrieved content only inside `<DATA untrusted="true">` blocks; `<`/`>` escaped so content cannot close the block; findings stored as agent claims; model output can only call registered, permitted capabilities | `test_untrusted_web_content_cannot_close_the_data_block` (+ benchmark case `injection`) |
| Malicious tool outputs | Output validated against the capability's schema; forged-tool results parsed host-side behind a random nonce marker | `test_malicious_tool_output_is_rejected_by_output_validation`, forge sandbox tests |
| Unauthorized privilege changes | Policies/grants only via owner/admin API (`policies:write`, `capabilities:manage`); restricted scopes cannot be placed in a policy; no agent capability touches permissions | `test_policies_reject_restricted_scopes_and_builtins_are_read_only`, `test_operator_cannot_decide_authorizations` |
| Secret exposure | Keys only via `NEMESIS_PROVIDER_*` / `NEMESIS_INTEGRATION_*` env var names, never stored or returned; app secrets cannot be referenced | `test_integrations_need_live_probe_and_never_store_secrets`, `test_provider_cannot_reference_application_secrets` |
| Resource exhaustion | Sandbox CPU/memory/pids/time limits, workspace + artifact quotas, daily execution/research/sandbox limits per policy, research budgets per mode | `test_workspace_quota_bounds_resource_use`, `test_sandbox_self_test_verifies_isolation` |
| Infinite task loops | Bounded cycles, forge repair limit, acquisition attempt budget, message loop limits | `test_acquisition_attempt_budget_prevents_endless_retries`, Phase 02 messaging tests |
| Duplicate execution | One open job per agent; identical pending authorizations deduplicated; approvals single-use | `test_restricted_action_requires_per_use_owner_authorization` |
| Uncontrolled replication | Population and clone limits (Phase 02) | `test_population_limit`, `test_clone_limits` |
| Unauthorized dependency installation | `deps.install` only for owner-allowlisted packages; anything else is a restricted `deps.request_install` | `test_dependency_installation_needs_allowlist_or_owner_authorization` |
| Paid provider fallback | Cost classes; `paid` and `unknown` blocked (also for routes/fallbacks) unless paid services are enabled | `test_unknown_and_paid_providers_are_blocked_without_paid_enable` |
| Execution after cancellation | Cancel checked before start and between steps; abandoned model calls block further tool actions | `test_no_execution_after_cancellation`, `test_model_call_cancellation_abandons_upstream_call` |
| Emergency stop | Broker refuses every capability while active; running sandbox containers are killed via their cancel predicate | `test_emergency_stop_blocks_capabilities`, `test_emergency_stop_kills_a_running_sandbox_task` (real container killed) |

Every denial is written to `capability_executions` (status `denied`/`cancelled`/`failed` with an error code)
plus `AuditLog` — an auditable record of refused operations.

**Sandbox:** Docker container per run, `--network none` (except an authorized, allowlisted package install),
read-only root, non-root uid 10001, `--cap-drop ALL`, `no-new-privileges`, limits, tmpfs `/tmp`, only the agent's own
workspace mounted. No Docker socket inside the sandbox or the Compose containers. Without Docker the sandbox is
unavailable — never a host fallback. Docker itself is a shared-kernel boundary; for hostile multi-tenant use a
stronger runtime (gVisor, Kata, Firecracker) should replace it.

## Known gaps (to address before any internet-facing deployment)
- Rate limiter is per-process memory; needs a shared store when scaled horizontally.
  Behind a reverse proxy all clients share the proxy IP unless trusted forwarded headers are configured.
- Frontend keeps the token in `sessionStorage` (XSS-exposed). Evaluate HttpOnly cookies + CSRF.
- No account lockout / MFA yet; no password reset flow (owner recreates via CLI).
- No TLS termination in the provided Compose file (localhost-only ports).
- Failed-login events store the submitted username (truncated to 64 chars).
- Backups and point-in-time recovery are not automated yet (Phase 22, earlier if data matters).
- Integration and provider URLs are admin-controlled and may point at private hosts (needed for local
  services); agent web fetches are SSRF-guarded, owner-configured endpoints are not.
- Provider `base_url` is admin-controlled and not restricted to an allowlist: an admin can point the
  backend at internal hosts (SSRF by design of a "local model" feature). Restrict network egress of
  the backend process in production.
- Prompt-injection defences reduce but cannot eliminate manipulation of the model's *outputs*; the
  guarantee is that outputs cannot exceed the agent's registered capabilities.
- Owner chat requests wait synchronously for the model (bounded by the provider timeout).

## Boundaries
- Implemented in Phase 03: sandboxed tool execution without host/Docker-socket access, per-capability
  permissions and budgets, untrusted-data handling of web/tool content, per-use owner approval for
  consequential actions (restricted scopes), agents cannot modify their own permissions.
- Still future: network egress policies per sandbox run beyond on/off, stronger isolation runtimes,
  payments / customer data / public releases (no capability exists for them).

## Reporting
Report vulnerabilities privately to the project owner. Do not open public issues for security problems.
