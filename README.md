# NEMESIS HOLY AGENT WORLD

An autonomous AI civilization and commercial innovation platform with a persistent,
explorable multiverse as its primary interface. **Current state: Phase 01 of 22 —
Foundation & Core Architecture.** See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md)
for exactly what works today; most of the vision in the
[constitution](PROJECT_CONSTITUTION.md) is not built yet.

## What works now
- Authenticated, role-based API (FastAPI + PostgreSQL) with audit logs and system events.
- World records with validated configuration, dimensions with coordinates, and portal connections.
- Agent records with a validated lifecycle (no autonomous runtime yet).
- A web interface showing real backend status and managing worlds, portals and agent records.

## Requirements
- Python 3.12+ (tested on 3.13), Node.js 22+, PostgreSQL 16.
- Docker is optional (Compose file provided, not yet verified).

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

# 4. Run (two terminals)
make backend         # http://localhost:8000  (API docs: /api/docs)
make frontend        # http://localhost:5173
```

## Tests
```bash
make test            # backend pytest (uses NEMESIS_TEST_DATABASE_URL — it is wiped!) + frontend vitest + build
```

## Docker (unverified in Phase 01)
```bash
cp .env.example .env   # set NEMESIS_SECRET_KEY and POSTGRES_PASSWORD
docker compose up --build
docker compose exec backend python -m nemesis.cli create-user --username elij --role owner
# UI: http://localhost:8080
```

## Documentation
[Constitution](PROJECT_CONSTITUTION.md) · [Roadmap](MASTER_ROADMAP.md) ·
[Architecture](ARCHITECTURE.md) · [Status](DEVELOPMENT_STATUS.md) ·
[Security](SECURITY_POLICY.md) · [Changelog](CHANGELOG.md) · [ADRs](docs/adr/)
