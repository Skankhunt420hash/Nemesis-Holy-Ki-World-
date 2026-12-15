"""Owner-started capability runs executed by the scheduler worker.

Long capabilities (deep research, tool development, technology hunting) must
not block an HTTP request. The owner enqueues a ``capability`` job for an
agent; the worker leases it and runs it through the broker *on behalf of the
agent* (the agent's permissions, budgets and policies apply). The agent's
lifecycle shows the real work: queued → executing → completed/failed → idle.
Cancellation: owner cancel / pause / emergency stop / lost lease → the
broker's cancel predicate turns true and the handler stops at its next
checkpoint (sandbox containers are killed, model calls abandoned).
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from sqlalchemy.orm import Session

from nemesis.agents.lifecycle import TransitionActor
from nemesis.agents.service import get_agent, transition_agent
from nemesis.capabilities import broker, catalog
from nemesis.capabilities.runtime import CapabilityContext
from nemesis.core.database import session_scope
from nemesis.core.errors import AppError, NotFoundError
from nemesis.domain.enums import AgentLifecycleState as S
from nemesis.domain.enums import JobSource, JobStatus
from nemesis.domain.models import Agent, SchedulerJob
from nemesis.events.service import record_event
from nemesis.scheduler import queue

JOB_KIND = "capability"


def enqueue(session: Session, agent_id: uuid.UUID, capability_id: str, arguments: dict[str, Any], *,
            actor_user_id: uuid.UUID, authorization_id: uuid.UUID | None = None) -> SchedulerJob:
    agent = get_agent(session, agent_id)
    if not agent.is_intelligent:
        raise AppError("Ordinary simulated creatures cannot run capabilities", code="not_intelligent")
    if catalog.resolve(session, capability_id) is None:
        raise NotFoundError(f"Unknown capability '{capability_id}'")
    if S(agent.lifecycle_state) is S.CREATED:
        transition_agent(session, agent, S.IDLE, actor=TransitionActor.RUNTIME, reason="activated for a capability run")
    if S(agent.lifecycle_state) is not S.IDLE:
        raise AppError(f"Agent must be idle (is {agent.lifecycle_state})", code="agent_busy")
    job = queue.enqueue(session, agent.id, source=JobSource.OWNER, priority=50,
                        payload={"capability": capability_id, "arguments": arguments,
                                 "authorization_id": str(authorization_id) if authorization_id else None},
                        requested_by_user_id=actor_user_id)
    job.kind = JOB_KIND
    transition_agent(session, agent, S.QUEUED, actor=TransitionActor.RUNTIME, reason=f"capability run {capability_id}")
    record_event(session, "capability.job_queued", agent_id=agent.id, actor_user_id=actor_user_id,
                 payload={"job_id": str(job.id), "capability": capability_id})
    return job


def execute(job_id: uuid.UUID, worker_id: str) -> str:
    with session_scope() as s:
        job = s.get(SchedulerJob, job_id)
        if job is None:
            return "missing"
        agent = s.get(Agent, job.agent_id)
        if agent is None or job.cancel_requested or agent.lifecycle_state not in (S.QUEUED.value, S.IDLE.value):
            queue.finish(s, job.id, JobStatus.CANCELLED, "cancelled before start")
            if agent is not None and agent.lifecycle_state == S.QUEUED.value:
                transition_agent(s, agent, S.IDLE, actor=TransitionActor.RUNTIME, reason="capability run cancelled")
            return "cancelled"
        if S(agent.lifecycle_state) is S.IDLE:
            transition_agent(s, agent, S.QUEUED, actor=TransitionActor.RUNTIME, reason="capability run")
        transition_agent(s, agent, S.EXECUTING, actor=TransitionActor.RUNTIME,
                         reason=f"capability {job.payload.get('capability')}")
        capability_id = job.payload["capability"]
        arguments = job.payload.get("arguments") or {}
        user_id = job.requested_by_user_id
        mode = agent.performance_mode
        agent_id = agent.id
        auth_id = uuid.UUID(job.payload["authorization_id"]) if job.payload.get("authorization_id") else None

    def stop() -> bool:
        with session_scope() as s:
            if queue.scheduler_settings(s)["emergency_stop"]:
                return True
            if not queue.heartbeat(s, job_id, worker_id):
                return True
            a = s.get(Agent, agent_id)
            return a is None or a.lifecycle_state in (S.PAUSED.value, S.ARCHIVED.value)

    started = time.monotonic()
    ctx = CapabilityContext(agent_id=agent_id, actor="owner", actor_user_id=user_id, job_id=job_id, mode=mode,
                            authorization_id=auth_id)
    try:
        with session_scope() as s:
            result = broker.invoke(s, ctx, capability_id, arguments, cancel=stop)
            outcome = result.model_dump(mode="json")
    except Exception as exc:  # never leave the agent stuck in "executing"
        outcome = {"ok": False, "error": f"internal error: {type(exc).__name__}", "status": "failed"}
    status = outcome.get("status") or ("succeeded" if outcome.get("ok") else "failed")
    with session_scope() as s:
        job = s.get(SchedulerJob, job_id)
        agent = s.get(Agent, agent_id)
        job.payload = {**job.payload, "result": {k: outcome.get(k) for k in ("ok", "status", "error", "error_code",
                                                                             "execution_id")},
                       "elapsed_s": round(time.monotonic() - started, 1)}
        if status == "cancelled":
            job.cancel_state = "stopped"
        s.flush()  # queue.finish reloads the job (populate_existing): persist the result first
        if auth_id is not None:
            from nemesis.capabilities import authorizations

            authorizations.mark_result(s, auth_id, bool(outcome.get("ok")), outcome.get("execution_id"))
        queue.finish(s, job_id, JobStatus.COMPLETED if outcome.get("ok") else (
            JobStatus.CANCELLED if status == "cancelled" else JobStatus.FAILED),
            None if outcome.get("ok") else str(outcome.get("error") or status)[:1000])
        if agent is not None and agent.lifecycle_state == S.EXECUTING.value:
            target = S.COMPLETED if outcome.get("ok") else S.FAILED
            transition_agent(s, agent, target, actor=TransitionActor.RUNTIME, reason=f"capability {status}")
            transition_agent(s, agent, S.IDLE, actor=TransitionActor.RUNTIME, reason="capability run finished")
        record_event(s, "capability.job_finished", agent_id=agent_id, actor_user_id=user_id,
                     payload={"job_id": str(job_id), "capability": capability_id, "status": status})
    return status
