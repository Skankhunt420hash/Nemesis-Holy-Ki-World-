"""Autonomous Agent Scheduler worker.

Runs as a separate process (``python -m nemesis.worker``). Safe to run several workers: leasing uses
SKIP LOCKED and each agent can have only one open job.

Autonomous cycles are only scheduled when BOTH the global switch and the
agent's own autonomy flag are on (both default OFF). Owner-requested cycles
run whenever a worker is running and no emergency stop is active.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import select, update

from nemesis.agents.lifecycle import TransitionActor
from nemesis.agents.service import transition_agent
from nemesis.capabilities import catalog
from nemesis.capabilities import jobs as capability_jobs
from nemesis.cognition.engine import execute_job
from nemesis.cognition.modes import resolve as resolve_mode
from nemesis.core.config import get_settings
from nemesis.core.database import session_scope
from nemesis.core.errors import AppError
from nemesis.core.time import utcnow
from nemesis.domain.enums import AgentLifecycleState as S
from nemesis.domain.enums import JobSource, ScheduleStatus
from nemesis.domain.models import Agent, SchedulerJob
from nemesis.resources import budget
from nemesis.scheduler import queue

logger = logging.getLogger("nemesis.scheduler")


class Worker:
    def __init__(self, worker_id: str | None = None) -> None:
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        cap = get_settings().global_max_concurrent_cycles
        self.pool = ThreadPoolExecutor(max_workers=cap, thread_name_prefix="nemesis-cycle")
        self.futures: dict[uuid.UUID, Future[str]] = {}
        catalog.load_plugins()

    # ------------------------------------------------------------------ steps

    def schedule_autonomous(self) -> int:
        """Queue cycles for agents whose autonomous run is due."""
        created = 0
        with session_scope() as s:
            settings = queue.scheduler_settings(s)
            if settings["emergency_stop"] or not settings["autonomy_enabled"]:
                return 0
            now = utcnow()
            s.execute(update(Agent).where(Agent.autonomy_enabled.is_(True), Agent.next_run_at > now,
                                          Agent.lifecycle_state == S.IDLE.value,
                                          Agent.schedule_status.in_([ScheduleStatus.IDLE.value]))
                      .values(schedule_status=ScheduleStatus.SLEEPING.value))
            due = list(s.scalars(select(Agent).where(
                Agent.autonomy_enabled.is_(True), Agent.is_intelligent.is_(True), Agent.lifecycle_state == S.IDLE.value,
                Agent.next_run_at <= now).order_by(Agent.next_run_at).limit(50).with_for_update(skip_locked=True)))
            for agent in due:
                if queue.open_job(s, agent.id) is not None:
                    continue
                if not budget.model_calls_available(s, agent.id):
                    agent.schedule_status = ScheduleStatus.WAITING_RESOURCES.value
                    agent.next_run_at = now + timedelta(minutes=15)
                    continue
                profile = resolve_mode(agent.performance_mode, agent.custom_limits)
                try:
                    queue.enqueue(s, agent.id, source=JobSource.AUTONOMOUS, priority=profile.priority)
                except AppError:
                    continue
                transition_agent(s, agent, S.QUEUED, actor=TransitionActor.RUNTIME, reason="autonomous schedule")
                agent.schedule_status = ScheduleStatus.ACTIVE.value
                agent.next_run_at = None
                created += 1
        return created

    def recover(self) -> int:
        with session_scope() as s:
            jobs = queue.recover_expired(s)
            for job in jobs:
                agent = s.get(Agent, job.agent_id)
                if agent is None:
                    continue
                state = S(agent.lifecycle_state)
                # The interrupted cycle's agent is reset so it can run again.
                if state in (S.THINKING, S.EXECUTING, S.WAITING_FOR_APPROVAL):
                    transition_agent(s, agent, S.FAILED, actor=TransitionActor.SYSTEM, reason="worker interrupted")
                    transition_agent(s, agent, S.IDLE, actor=TransitionActor.RUNTIME, reason="recovered after interruption")
                if job.status == "queued" and S(agent.lifecycle_state) is S.IDLE:
                    transition_agent(s, agent, S.QUEUED, actor=TransitionActor.RUNTIME, reason="re-queued after interruption")
            return len(jobs)

    def lease(self) -> list[uuid.UUID]:
        with session_scope() as s:
            settings = queue.scheduler_settings(s)
            if settings["emergency_stop"]:
                return []
            limit = min(int(settings["max_concurrent"]), get_settings().global_max_concurrent_cycles)
            free = limit - queue.running_count(s)
            return [j.id for j in queue.lease_jobs(s, self.worker_id, free)]

    def _run_with_heartbeat(self, job_id: uuid.UUID) -> str:
        """Run one cycle while a side thread keeps its lease alive, so a slow
        model call (up to the provider timeout) never lets the lease expire."""
        done = threading.Event()
        interval = max(1.0, get_settings().job_lease_seconds / 3)

        def beat() -> None:
            while not done.wait(interval):
                try:
                    with session_scope() as s:
                        queue.heartbeat(s, job_id, self.worker_id)
                except Exception:  # pragma: no cover - next beat retries
                    logger.warning("heartbeat_failed", exc_info=True)

        thread = threading.Thread(target=beat, name=f"lease-{job_id}", daemon=True)
        thread.start()
        try:
            with session_scope() as s:
                job = s.get(SchedulerJob, job_id)
                kind = job.kind if job is not None else ""
            if kind == capability_jobs.JOB_KIND:
                return capability_jobs.execute(job_id, self.worker_id)
            return execute_job(job_id, self.worker_id)
        finally:
            done.set()
            thread.join(timeout=5)

    def tick(self, wait: bool = False) -> dict[str, int]:
        self.futures = {k: f for k, f in self.futures.items() if not f.done()}
        recovered = self.recover()
        scheduled = self.schedule_autonomous()
        leased = self.lease()
        for job_id in leased:
            self.futures[job_id] = self.pool.submit(self._run_with_heartbeat, job_id)
        if wait:
            for f in list(self.futures.values()):
                f.result()
        return {"recovered": recovered, "scheduled": scheduled, "started": len(leased), "running": len(self.futures)}

    def run_forever(self, stop: threading.Event) -> None:
        interval = get_settings().scheduler_tick_seconds
        logger.info("scheduler_started", extra={"worker_id": self.worker_id})
        while not stop.is_set():
            try:
                self.tick()
            except Exception:
                logger.exception("scheduler_tick_failed")
            stop.wait(interval)
        self.pool.shutdown(wait=True, cancel_futures=False)
        logger.info("scheduler_stopped", extra={"worker_id": self.worker_id})
