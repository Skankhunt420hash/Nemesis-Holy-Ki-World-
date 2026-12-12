# ADR 0002 — Authentication: opaque server-side sessions

**Status:** accepted · **Date:** 2026-12-12

## Decision
Bearer tokens are 256-bit random values. The database stores only
`HMAC-SHA256(NEMESIS_SECRET_KEY, token)`. Passwords use stdlib `scrypt` (N=2^15, r=8, p=1).
There are no default accounts; the first owner is created with `python -m nemesis.cli create-user`.

## Rationale
- Revocable immediately (logout, role change, deactivation) — unlike stateless JWTs.
- No extra dependency (PyJWT/passlib/argon2) needed.
- A DB leak alone does not reveal usable tokens.

## Consequences
- One DB lookup per authenticated request (indexed, acceptable).
- Tokens are kept in `sessionStorage` by the frontend (cleared when the tab closes). An
  HttpOnly-cookie flow with CSRF protection should be evaluated before any public deployment.
