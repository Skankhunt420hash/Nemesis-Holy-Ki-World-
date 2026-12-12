from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.api.schemas import RoleChange, UserCreate, UserOut
from nemesis.agents.service import emergency_stop
from nemesis.audit.service import audit
from nemesis.core.database import get_db
from nemesis.core.errors import AppError, PermissionDeniedError
from nemesis.domain.enums import UserRole
from nemesis.domain.models import AuditLog, User
from nemesis.scheduler import queue
from nemesis.security.deps import Principal, client_ip, require
from nemesis.security.permissions import Permission
from nemesis.security.users import change_role, create_user

router = APIRouter(prefix="/admin", tags=["admin"])


class AuditOut(BaseModel):
    id: int
    actor_type: str
    actor_user_id: uuid.UUID | None
    action: str
    outcome: str
    target_type: str | None
    target_id: str | None
    client_ip: str | None
    details: dict
    created_at: datetime

    model_config = {"from_attributes": True}


class EmergencyStopRequest(BaseModel):
    reason: str


@router.get("/users", response_model=list[UserOut])
def list_users(
    _: Principal = Depends(require(Permission.USERS_READ)), db: Session = Depends(get_db)
) -> list[User]:
    return list(db.scalars(select(User).order_by(User.created_at)))


@router.post("/users", response_model=UserOut, status_code=201)
def add_user(
    body: UserCreate, principal: Principal = Depends(require(Permission.USERS_WRITE)), db: Session = Depends(get_db)
) -> User:
    if body.role == UserRole.OWNER and principal.user.role != UserRole.OWNER.value:
        raise PermissionDeniedError("Only owners can create owner accounts")
    try:
        user = create_user(
            db,
            username=body.username,
            password=body.password,
            role=body.role,
            email=body.email,
            actor_user_id=principal.user.id,
        )
    except ValueError as exc:
        raise AppError(str(exc), code="weak_password") from exc
    db.commit()
    return user


@router.put("/users/{user_id}/role", response_model=UserOut)
def set_role(
    user_id: uuid.UUID,
    body: RoleChange,
    principal: Principal = Depends(require(Permission.USERS_MANAGE_ROLES)),
    db: Session = Depends(get_db),
) -> User:
    user = change_role(db, actor=principal.user, target_id=user_id, new_role=body.role)
    db.commit()
    return user


@router.get("/audit", response_model=list[AuditOut])
def list_audit(
    limit: int = Query(100, ge=1, le=500),
    action: str | None = Query(None, max_length=80),
    _: Principal = Depends(require(Permission.AUDIT_READ)),
    db: Session = Depends(get_db),
) -> list[AuditLog]:
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    return list(db.scalars(stmt))


@router.post("/emergency-stop")
def trigger_emergency_stop(
    body: EmergencyStopRequest,
    request: Request,
    principal: Principal = Depends(require(Permission.SYSTEM_EMERGENCY_STOP)),
    db: Session = Depends(get_db),
) -> dict:
    """Stop everything: block new scheduling, cancel queued/running cycles and
    pause every active agent. Remains in force until explicitly released."""
    queue.update_scheduler_settings(db, {"emergency_stop": True}, actor_user_id=principal.user.id)
    cancelled = queue.cancel_all(db, reason=f"emergency stop: {body.reason[:200]}")
    paused = emergency_stop(db, actor_user_id=principal.user.id, reason=body.reason[:500])
    audit(
        db,
        action="system.emergency_stop",
        actor_user_id=principal.user.id,
        client_ip=client_ip(request),
        details={"paused_agents": len(paused), "cancelled_jobs": cancelled, "reason": body.reason[:500]},
    )
    db.commit()
    return {"paused_agent_ids": [str(a) for a in paused], "cancelled_jobs": cancelled, "emergency_stop": True}


@router.post("/emergency-stop/release")
def release_emergency_stop(
    request: Request,
    principal: Principal = Depends(require(Permission.SYSTEM_EMERGENCY_STOP)),
    db: Session = Depends(get_db),
) -> dict:
    """Allow scheduling again. Paused agents stay paused until resumed individually."""
    queue.update_scheduler_settings(db, {"emergency_stop": False}, actor_user_id=principal.user.id)
    audit(db, action="system.emergency_stop_released", actor_user_id=principal.user.id, client_ip=client_ip(request))
    db.commit()
    return {"emergency_stop": False}
