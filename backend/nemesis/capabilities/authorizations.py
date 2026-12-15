"""Owner decisions on restricted actions requested by agents."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.errors import AppError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import AuthorizationStatus
from nemesis.domain.models import AuthorizationRequest
from nemesis.events.service import record_event


def get(session: Session, request_id: uuid.UUID) -> AuthorizationRequest:
    r = session.get(AuthorizationRequest, request_id)
    if r is None:
        raise NotFoundError("Authorization request not found")
    return r


def list_requests(session: Session, status: str | None = None, agent_id: uuid.UUID | None = None
                  ) -> list[AuthorizationRequest]:
    stmt = select(AuthorizationRequest).order_by(AuthorizationRequest.created_at.desc()).limit(200)
    if status:
        stmt = stmt.where(AuthorizationRequest.status == status)
    if agent_id:
        stmt = stmt.where(AuthorizationRequest.agent_id == agent_id)
    return list(session.scalars(stmt))


def decide(session: Session, r: AuthorizationRequest, approve: bool, note: str, *, actor_user_id: uuid.UUID
           ) -> AuthorizationRequest:
    if r.status != AuthorizationStatus.PENDING.value:
        raise AppError(f"Request is already {r.status}", code="already_decided")
    r.status = (AuthorizationStatus.APPROVED if approve else AuthorizationStatus.REJECTED).value
    r.decided_by_user_id, r.decided_at, r.decision_note = actor_user_id, utcnow(), note[:2000]
    audit(session, action="authorization.approve" if approve else "authorization.reject", actor_user_id=actor_user_id,
          target_type="authorization_request", target_id=r.id,
          details={"capability": r.capability_key, "scope": r.restricted_scope, "agent_id": str(r.agent_id)})
    record_event(session, "authorization.approved" if approve else "authorization.rejected", agent_id=r.agent_id,
                 actor_user_id=actor_user_id, payload={"authorization_request_id": str(r.id),
                                                       "capability": r.capability_key})
    return r


def mark_result(session: Session, request_id: uuid.UUID, ok: bool, execution_id: str | None) -> None:
    r = session.get(AuthorizationRequest, request_id)
    if r is None or r.status != AuthorizationStatus.APPROVED.value:
        return
    r.status = (AuthorizationStatus.EXECUTED if ok else AuthorizationStatus.FAILED).value
    if execution_id:
        r.execution_id = uuid.UUID(execution_id)
    record_event(session, "authorization.executed" if ok else "authorization.failed", agent_id=r.agent_id,
                 payload={"authorization_request_id": str(r.id), "execution_id": execution_id})


def serialize(r: AuthorizationRequest) -> dict[str, Any]:
    return {"id": str(r.id), "agent_id": str(r.agent_id), "capability_key": r.capability_key,
            "arguments": r.arguments, "reason": r.reason, "restricted_scope": r.restricted_scope, "status": r.status,
            "decided_by_user_id": str(r.decided_by_user_id) if r.decided_by_user_id else None,
            "decided_at": r.decided_at.isoformat() if r.decided_at else None, "decision_note": r.decision_note,
            "execution_id": str(r.execution_id) if r.execution_id else None, "created_at": r.created_at.isoformat()}
