"""Persistent job queue with leases (PostgreSQL ``FOR UPDATE SKIP LOCKED``).

* At most one open (queued/running) job per agent — enforced by a partial
  unique index, so duplicate work is impossible even across processes.
* A running job holds a lease. Expired leases are recovered on every tick:
  re-queued while attempts remain, otherwise failed.
* Global switches (``system_settings['scheduler']``): autonomy enabled
  (default OFF), max concurrent cycles, emergency stop.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.config import get_settings
from nemesis.core.errors import AppError, ConflictError
from nemesis.core.time import utcnow
from nemesis.domain.enums import JobSource, JobStatus
from nemesis.domain.models import SchedulerJob, SystemSetting
from nemesis.events.service import EventSeverity, record_event

SETTINGS_KEY = "scheduler"
OPEN_STATUSES = (JobStatus.QUEUED.value, JobStatus.RUNNING.value)


def scheduler_settings(session: Session) -> dict[str, Any]:
    row = session.get(SystemSetting, SETTINGS_KEY)
    defaults = {"autonomy_enabled": False, "max_concurrent": 1, "emergency_stop": False}
    return {**defaults, **(row.value if row else {})}


def update_scheduler_settings(session: Session, changes: dict[str, Any], *, actor_user_id: uuid.UUID | None) -> dict[str, Any]:
    current = scheduler_settings(session)
    if "max_concurrent" in changes:
        cap = get_settings().global_max_concurrent_cycles
        if not 1 <= int(changes["max_concurrent"]) <= cap:
            raise AppError(f"max_concurrent must be between 1 and {cap}", code="limit_exceeded")
    new = {**current, **changes}
    row = session.get(SystemSetting, SETTINGS_KEY)
    if row is None:
        row = SystemSetting(key=SETTINGS_KEY, value=new)
        session.add(row)
    else:
        row.value = new
    row.updated_by_user_id = actor_user_id
    audit(session, action="scheduler.settings", actor_user_id=actor_user_id, target_type="system", target_id=SETTINGS_KEY,
          details={"changes": changes})
    record_event(session, "scheduler.settings_changed", actor_user_id=actor_user_id,
                 severity=EventSeverity.WARNING if changes.get("emergency_stop") else EventSeverity.INFO,
                 payload={"changes": changes})
    return new


def open_job(session: Session, agent_id: uuid.UUID) -> SchedulerJob | None:
    return session.scalar(select(SchedulerJob).where(SchedulerJob.agent_id == agent_id, SchedulerJob.status.in_(OPEN_STATUSES)))


def enqueue(
    session: Session, agent_id: uuid.UUID, *, source: JobSource, priority: int = 0, payload: dict | None = None,
    available_at=None, requested_by_user_id: uuid.UUID | None = None,
) -> SchedulerJob:
    if scheduler_settings(session)["emergency_stop"]:
        raise AppError("Emergency stop is active: no execution can be scheduled", code="emergency_stop_active")
    if open_job(session, agent_id) is not None:
        raise ConflictError("This agent already has a queued or running cycle", code="job_already_open")
    job = SchedulerJob(agent_id=agent_id, source=source.value, priority=priority, payload=payload or {},
                       available_at=available_at or utcnow(), requested_by_user_id=requested_by_user_id)
    nested = session.begin_nested()
    try:
        session.add(job)
        session.flush()
        nested.commit()
    except IntegrityError as exc:  # concurrent enqueue lost the race to the unique index
        nested.rollback()
        raise ConflictError("This agent already has a queued or running cycle", code="job_already_open") from exc
    record_event(session, "scheduler.job_queued", agent_id=agent_id, actor_user_id=requested_by_user_id,
                 payload={"job_id": str(job.id), "source": job.source, "priority": priority})
    return job


def cancel_open(session: Session, agent_id: uuid.UUID, *, reason: str) -> SchedulerJob | None:
    """Cancel a queued job immediately; flag a running job for cancellation."""
    job = open_job(session, agent_id)
    if job is None:
        return None
    if job.status == JobStatus.QUEUED.value:
        job.status = JobStatus.CANCELLED.value
        job.finished_at = utcnow()
        job.error = reason[:1000]
    else:
        job.cancel_requested = True
        # Running work stops at its next checkpoint; until then the stop is pending.
        job.cancel_state = "pending"
    record_event(session, "scheduler.job_cancel_requested", agent_id=agent_id,
                 payload={"job_id": str(job.id), "status": job.status, "reason": reason[:200]})
    return job


def cancel_all(session: Session, *, reason: str) -> int:
    queued = session.execute(
        update(SchedulerJob).where(SchedulerJob.status == JobStatus.QUEUED.value)
        .values(status=JobStatus.CANCELLED.value, finished_at=utcnow(), error=reason[:1000])
    ).rowcount or 0
    running = session.execute(
        update(SchedulerJob).where(SchedulerJob.status == JobStatus.RUNNING.value).values(cancel_requested=True, cancel_state="pending")
    ).rowcount or 0
    return queued + running


def running_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(SchedulerJob).where(SchedulerJob.status == JobStatus.RUNNING.value)) or 0


def lease_jobs(session: Session, worker_id: str, limit: int) -> list[SchedulerJob]:
    """Atomically claim up to ``limit`` due jobs (highest priority first)."""
    if limit <= 0:
        return []
    stmt = (
        select(SchedulerJob)
        .where(SchedulerJob.status == JobStatus.QUEUED.value, SchedulerJob.available_at <= utcnow())
        .order_by(SchedulerJob.priority.desc(), SchedulerJob.available_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    jobs = list(session.scalars(stmt))
    lease = timedelta(seconds=get_settings().job_lease_seconds)
    now = utcnow()
    for job in jobs:
        job.status = JobStatus.RUNNING.value
        job.lease_owner = worker_id
        job.lease_expires_at = now + lease
        job.attempts += 1
        job.started_at = now
    return jobs


def heartbeat(session: Session, job_id: uuid.UUID, worker_id: str) -> bool:
    """Extend the lease. Returns False if the job should stop (cancelled / lost lease)."""
    job = session.get(SchedulerJob, job_id, populate_existing=True)
    if job is None or job.status != JobStatus.RUNNING.value or job.lease_owner != worker_id:
        return False
    job.lease_expires_at = utcnow() + timedelta(seconds=get_settings().job_lease_seconds)
    return not job.cancel_requested


def finish(session: Session, job_id: uuid.UUID, status: JobStatus, error: str | None = None) -> None:
    job = session.get(SchedulerJob, job_id, populate_existing=True)
    if job is None:
        return
    job.status = status.value
    job.finished_at = utcnow()
    job.lease_expires_at = None
    if error:
        job.error = error[:1000]


def recover_expired(session: Session) -> list[SchedulerJob]:
    """Handle jobs whose worker died (lease expired)."""
    jobs = list(session.scalars(
        select(SchedulerJob).where(SchedulerJob.status == JobStatus.RUNNING.value, SchedulerJob.lease_expires_at < utcnow())
        .with_for_update(skip_locked=True)
    ))
    for job in jobs:
        if job.cancel_requested or job.attempts >= job.max_attempts:
            job.status = JobStatus.CANCELLED.value if job.cancel_requested else JobStatus.FAILED.value
            job.finished_at = utcnow()
            job.error = "lease expired (worker interrupted)"
        else:
            job.status = JobStatus.QUEUED.value
            job.available_at = utcnow()
        job.lease_owner = None
        job.lease_expires_at = None
        record_event(session, "scheduler.job_recovered", agent_id=job.agent_id, severity=EventSeverity.WARNING,
                     payload={"job_id": str(job.id), "new_status": job.status, "attempts": job.attempts})
    return jobs
