# NEMESIS HOLY AGENT WORLD — developer commands (run from repository root).
# Requires a populated .env (see .env.example).
SHELL := /bin/bash
VENV := backend/.venv
PY := $(VENV)/bin/python
LOAD_ENV := set -a; [ -f .env ] && . ./.env; set +a;

.PHONY: install install-backend install-frontend migrate seed backend worker worker-once frontend test test-backend test-frontend build demo-orion demo-orion-phase03 sandbox-image

install: install-backend install-frontend

install-backend:
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -r backend/requirements-dev.txt

install-frontend:
	cd frontend && npm ci --no-audit --no-fund

migrate:
	$(LOAD_ENV) cd backend && .venv/bin/alembic upgrade head

seed:
	$(LOAD_ENV) cd backend && .venv/bin/python -m nemesis.cli seed-genesis

backend:
	$(LOAD_ENV) cd backend && .venv/bin/uvicorn --factory nemesis.main:create_app --reload --port 8000

# Autonomous Agent Scheduler worker: executes queued cognitive cycles.
worker:
	$(LOAD_ENV) cd backend && .venv/bin/python -m nemesis.worker

worker-once:
	$(LOAD_ENV) cd backend && .venv/bin/python -m nemesis.worker --once

# Real end-to-end demo against a configured local model (see README "Local AI model").
demo-orion:
	$(LOAD_ENV) cd backend && .venv/bin/python scripts/demo_orion.py

# Phase 03 demo (needs NEMESIS_WEB_RESEARCH_ENABLED=true, NEMESIS_SANDBOX_ENABLED=true and a local model).
demo-orion-phase03:
	$(LOAD_ENV) cd backend && .venv/bin/python scripts/demo_orion_phase03.py

# Build the isolated sandbox image used for workspaces, tests and forged tools.
sandbox-image:
	docker build -t nemesis-sandbox:0.3 infra/sandbox

frontend:
	cd frontend && npm run dev

test: test-backend test-frontend

test-backend:
	$(LOAD_ENV) cd backend && .venv/bin/pytest

test-frontend:
	cd frontend && npm test && npm run build

build:
	cd frontend && npm run build
