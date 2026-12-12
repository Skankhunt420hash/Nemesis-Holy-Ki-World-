"""Append-only audit logging."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy.orm import Session

from nemesis.domain.models import AuditLog

logger = logging.getLogger("nemesis.audit")


def audit(
    session: Session,
    *,
    action: str,
    outcome: str = "success",
    actor_user_id: uuid.UUID | None = None,
    actor_type: str | None = None,
    target_type: str | None = None,
    target_id: str | uuid.UUID | None = None,
    client_ip: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_type=actor_type or ("user" if actor_user_id else "anonymous"),
        actor_user_id=actor_user_id,
        action=action,
        outcome=outcome,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        client_ip=client_ip,
        details=details or {},
    )
    session.add(entry)
    logger.info("audit", extra={"action": action, "outcome": outcome, "target_type": target_type})
    return entry


def audit_isolated(**kwargs: Any) -> None:
    """Write an audit entry in its own transaction (used for denied requests,
    whose request transaction will be rolled back)."""
    from nemesis.core.database import session_scope

    try:
        with session_scope() as session:
            audit(session, **kwargs)
    except Exception:  # pragma: no cover
        logger.exception("audit_write_failed")
