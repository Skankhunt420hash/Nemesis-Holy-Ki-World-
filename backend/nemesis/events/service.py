"""Persistent system event foundation.

Events are written in the same transaction as the change they describe, then
published to in-process subscribers *after* commit. The subscriber hook is the
interface future real-time transports (WebSocket / SSE) will attach to.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from enum import StrEnum
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.domain.models import SystemEvent

logger = logging.getLogger("nemesis.events")


class EventType(StrEnum):
    WORLD_CREATED = "world.created"
    WORLD_UPDATED = "world.updated"
    PORTAL_REGISTERED = "portal.registered"
    AGENT_CREATED = "agent.created"
    AGENT_LIFECYCLE_CHANGED = "agent.lifecycle_changed"
    PERMISSION_CHANGED = "security.permission_changed"
    USER_CREATED = "security.user_created"
    SECURITY_LOGIN_FAILED = "security.login_failed"
    SECURITY_ACCESS_DENIED = "security.access_denied"
    SECURITY_RATE_LIMITED = "security.rate_limited"
    EMERGENCY_STOP = "security.emergency_stop"
    SYSTEM_ERROR = "system.error"


class EventSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


Subscriber = Callable[[dict[str, Any]], None]
_subscribers: list[Subscriber] = []


def subscribe(callback: Subscriber) -> Callable[[], None]:
    """Register an in-process subscriber. Returns an unsubscribe function."""
    _subscribers.append(callback)
    return lambda: _subscribers.remove(callback) if callback in _subscribers else None


def serialize(evt: SystemEvent) -> dict[str, Any]:
    return {
        "id": evt.id,
        "event_type": evt.event_type,
        "severity": evt.severity,
        "world_id": str(evt.world_id) if evt.world_id else None,
        "agent_id": str(evt.agent_id) if evt.agent_id else None,
        "actor_user_id": str(evt.actor_user_id) if evt.actor_user_id else None,
        "payload": evt.payload,
        "created_at": evt.created_at.isoformat() if evt.created_at else None,
    }


def record_event(
    session: Session,
    event_type: EventType | str,
    *,
    severity: EventSeverity = EventSeverity.INFO,
    world_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> SystemEvent:
    evt = SystemEvent(
        event_type=str(event_type),
        severity=str(severity),
        world_id=world_id,
        agent_id=agent_id,
        actor_user_id=actor_user_id,
        payload=payload or {},
    )
    session.add(evt)
    pending: list[SystemEvent] = session.info.setdefault("nemesis_pending_events", [])
    pending.append(evt)
    return evt


@sa_event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    pending: list[SystemEvent] = session.info.pop("nemesis_pending_events", [])
    if not pending or not _subscribers:
        return
    for evt in pending:
        data = serialize(evt)
        for callback in list(_subscribers):
            try:
                callback(data)
            except Exception:  # pragma: no cover
                logger.exception("event_subscriber_failed")


@sa_event.listens_for(Session, "after_rollback")
def _discard_on_rollback(session: Session) -> None:
    session.info.pop("nemesis_pending_events", None)


def list_events(
    session: Session,
    *,
    after_id: int | None = None,
    event_type: str | None = None,
    world_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[SystemEvent]:
    stmt = select(SystemEvent)
    if after_id is not None:
        stmt = stmt.where(SystemEvent.id > after_id).order_by(SystemEvent.id.asc())
    else:
        stmt = stmt.order_by(SystemEvent.id.desc())
    if event_type:
        stmt = stmt.where(SystemEvent.event_type == event_type)
    if world_id:
        stmt = stmt.where(SystemEvent.world_id == world_id)
    if agent_id:
        stmt = stmt.where(SystemEvent.agent_id == agent_id)
    return list(session.scalars(stmt.limit(limit)))
