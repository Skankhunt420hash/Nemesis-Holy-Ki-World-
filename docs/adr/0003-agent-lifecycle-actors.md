# ADR 0003 — Agent lifecycle actors

**Status:** accepted · **Date:** 2026-12-12

## Decision
Lifecycle transitions are validated by a transition table **and** by actor type.
Human operators can only move agents into administrative states (`idle`, `paused`, `archived`).
Work states (`queued`, `thinking`, `executing`, `waiting_for_approval`, `completed`, `failed`)
are reserved for the agent runtime (none exists in Phase 01).

## Rationale
Allowing a human to set an agent to "thinking" or "completed" would fabricate activity,
violating the constitution's "never fabricate completed agent tasks" rule.

## Consequences
Until Phase 02 the API can only create agent records and administer them; the runtime-only
paths are exercised by service-level tests.
