# CLAUDE.md — instructions for Claude Code sessions

## Before modifying anything, read (in this order)
1. `PROJECT_CONSTITUTION.md` — permanent, binding requirements and absolute rules.
2. `MASTER_ROADMAP.md` — the 22 phases; only work on the phase the owner requested.
3. `DEVELOPMENT_STATUS.md` — what is actually implemented, known limitations, open bugs.
4. `ARCHITECTURE.md` and `SECURITY_POLICY.md` before touching structure or security.

## Non-negotiables
- Never fake functionality, test results, agent work, financial results or activity.
- Do not start a new phase unless the owner explicitly asks for it.
- Mark unimplemented UI as **Planned**; never build decorative "fake" features.
- No mandatory paid AI dependencies. Paid services and external execution stay disabled by default.
- Agents never get host terminal / Docker socket access, and never escalate their own permissions.
- Simulated authority (kings, CEOs) never maps to software permissions.
- Every state-changing service call writes an `AuditLog` entry and (where relevant) a `SystemEvent`, in the same transaction.
- Never commit secrets. `.env` is gitignored; update `.env.example` when adding settings.

## Layout
- `backend/nemesis/` — FastAPI app (`core`, `security`, `audit`, `events`, `domain`, `worlds`, `agents`, `genesis`, `brain`, `cognition`, `memory`, `scheduler`, `capabilities` (broker, policies), `research`, `sandbox`, `artifacts`, `forge`, `acquisition`, `skills`, `integrations`, `business`, `simulation`, `api`, `fixtures`).
- `infra/sandbox/` — sandbox image (`make sandbox-image`). Code from agents/forged tools runs only there.
- `backend/migrations/` — Alembic. **Every model change needs a migration**; then run `alembic check`.
  If you add a revision, update `EXPECTED_REVISION` in `nemesis/api/system.py`.
- `frontend/src/` — React + TypeScript + Vite. Module registry in `src/navigation.ts`.
- `docs/adr/` — architecture decision records. Write one for any significant technical decision.

## Commands (from repo root, with a populated `.env`)
- `make install` · `make migrate` · `make seed` · `make backend` · `make frontend`
- `make test` (backend pytest against `NEMESIS_TEST_DATABASE_URL` + frontend vitest + build)

## Definition of done for any change
1. Tests added/updated and **actually run**; report real output.
2. `DEVELOPMENT_STATUS.md` and `CHANGELOG.md` updated with honest results.
3. Known limitations documented.
