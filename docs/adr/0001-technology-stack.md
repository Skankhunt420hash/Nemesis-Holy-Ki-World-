# ADR 0001 — Phase 01 technology stack

**Status:** accepted · **Date:** 2026-12-12

## Decision
Use the preferred stack from the master prompt, with versions verified against the
available registries on 2026-12-12:

- Backend: Python 3.13, FastAPI 0.168, SQLAlchemy 2.1 (sync), Alembic 1.20, psycopg 3.3, pydantic-settings.
- Database: PostgreSQL 16 (local install for development; `postgres:16-alpine` in Compose).
- Frontend: React 19.3, TypeScript 7.0, Vite 8.4, Vitest 5.1 + Testing Library + jsdom.
- No router/state libraries: a 25-line hash router and React context suffice for Phase 01.

## Rationale
- Synchronous SQLAlchemy keeps services simple; FastAPI runs sync endpoints in a threadpool.
  Async can be adopted per-module later without schema changes.
- Tests run against real PostgreSQL (not SQLite) because the schema uses JSONB and CHECK constraints.

## Consequences
- `NEMESIS_TEST_DATABASE_URL` must point to a disposable PostgreSQL database.
