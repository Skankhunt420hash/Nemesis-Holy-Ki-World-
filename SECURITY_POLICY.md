# Security Policy

Security is implemented from Phase 01 and reviewed in every phase.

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

## Known gaps (to address before any internet-facing deployment)
- Rate limiter is per-process memory; needs a shared store when scaled horizontally.
  Behind a reverse proxy all clients share the proxy IP unless trusted forwarded headers are configured.
- Frontend keeps the token in `sessionStorage` (XSS-exposed). Evaluate HttpOnly cookies + CSRF.
- No account lockout / MFA yet; no password reset flow (owner recreates via CLI).
- No TLS termination in the provided Compose file (localhost-only ports).
- Failed-login events store the submitted username (truncated to 64 chars).
- Backups and point-in-time recovery are not automated yet (Phase 22, earlier if data matters).

## Future boundaries (designed, not implemented)
- Agent tool execution only in isolated sandboxes without host/Docker-socket access, with
  network egress policies, per-capability permissions and budgets (`agents/interfaces.py`).
- All web/tool content is treated as **untrusted data**, never as instructions (`ToolResult.untrusted`).
- Consequential external actions (payments, customer data, public releases) require explicit
  human approval (`waiting_for_approval` state, `ToolSpec.requires_approval`).
- Agents can never modify their own permissions or disable security controls (constitution §D, §M).

## Reporting
Report vulnerabilities privately to the project owner. Do not open public issues for security problems.
