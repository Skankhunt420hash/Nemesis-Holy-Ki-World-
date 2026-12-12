from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from nemesis.api.schemas import LoginRequest, LoginResponse, MeResponse, UserOut
from nemesis.audit.service import audit, audit_isolated
from nemesis.core.database import get_db, session_scope
from nemesis.core.errors import AuthenticationError, RateLimitedError
from nemesis.events.service import EventSeverity, EventType, record_event
from nemesis.security.deps import Principal, client_ip, get_principal, login_rate_limiter
from nemesis.security.users import authenticate, issue_session, revoke_session

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> LoginResponse:
    ip = client_ip(request) or "unknown"
    if not login_rate_limiter().allow(ip):
        with session_scope() as s:
            record_event(s, EventType.SECURITY_RATE_LIMITED, severity=EventSeverity.WARNING, payload={"scope": "login"})
        audit_isolated(action="auth.login", outcome="denied", client_ip=ip, details={"reason": "rate_limited"})
        raise RateLimitedError("Too many login attempts; try again later")

    user = authenticate(db, body.username, body.password)
    if user is None:
        with session_scope() as s:
            record_event(
                s, EventType.SECURITY_LOGIN_FAILED, severity=EventSeverity.WARNING, payload={"username": body.username[:64]}
            )
        audit_isolated(action="auth.login", outcome="denied", client_ip=ip, details={"username": body.username[:64]})
        raise AuthenticationError("Invalid username or password")

    token, auth_session = issue_session(db, user)
    audit(db, action="auth.login", actor_user_id=user.id, client_ip=ip, target_type="user", target_id=user.id)
    db.commit()
    principal = Principal(user=user, session_id=auth_session.id)
    return LoginResponse(
        access_token=token,
        expires_at=auth_session.expires_at,
        user=UserOut.model_validate(user),
        permissions=sorted(p.value for p in principal.permissions),
    )


@router.post("/logout", status_code=204)
def logout(request: Request, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> None:
    revoke_session(db, principal.session_id)  # type: ignore[arg-type]
    audit(db, action="auth.logout", actor_user_id=principal.user.id, client_ip=client_ip(request))
    db.commit()


@router.get("/me", response_model=MeResponse)
def me(principal: Principal = Depends(get_principal)) -> MeResponse:
    return MeResponse(
        user=UserOut.model_validate(principal.user), permissions=sorted(p.value for p in principal.permissions)
    )
