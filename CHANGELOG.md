# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/), versions follow SemVer.

## [0.1.0] — 2026-12-12 — Phase 01: Foundation & Core Architecture

### Added
- Permanent documentation: constitution, 22-phase roadmap, architecture, security policy, development status, CLAUDE.md, ADRs 0001–0003.
- Backend (FastAPI): env-based config with mandatory strong secret, JSON structured logging with request ids, uniform error envelope, health/readiness/version endpoints, OpenAPI docs.
- PostgreSQL schema for 21 foundation tables via Alembic migration `0001_initial`.
- Authentication (opaque hashed session tokens, scrypt passwords), RBAC with four roles, admin user management, role changes with session revocation, audit log API, emergency stop.
- World service: create/list/get/update worlds with validated configuration, optimistic versioning, primary dimension with designation and coordinates; portal registration with validation (no self-portals, no duplicates, missing-world detection, limits).
- Agent foundation: agent records with identity, lifecycle state machine with actor rules, persistent transition history, runtime interface contracts, capability registry contract.
- Persistent system events with cursor polling API and post-commit subscriber hook.
- CLI: `create-user`, `seed-genesis` (GENESIS C-63 development fixture), `list-users`.
- Frontend (React/TS/Vite): NEMESIS dark interface, 10-module navigation with planned modules marked, login, Command Center (live health/readiness/version/events), Multiverse (worlds + portals + portal registration), World Builder (create + configure), Agents (records + administrative transitions), System Settings. PWA manifest.
- Tests: 186 backend tests (pytest, real PostgreSQL), 12 frontend tests (Vitest); production build.
- Docker: backend/frontend Dockerfiles and `docker-compose.yml` (unverified — no Docker daemon available during Phase 01).
