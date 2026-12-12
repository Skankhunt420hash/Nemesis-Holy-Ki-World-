"""FastAPI dependencies for authentication and permission enforcement."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit_isolated
from nemesis.core.config import get_settings
from nemesis.core.database import get_db
from nemesis.core.errors import AuthenticationError, PermissionDeniedError, RateLimitedError
from nemesis.core.time import utcnow
from nemesis.domain.models import AuthSession, User
from nemesis.security.permissions import Permission, has_permission, permissions_for
from nemesis.security.rate_limit import SlidingWindowRateLimiter
from nemesis.security.tokens import hash_token

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    user: User
    session_id: object

    @property
    def permissions(self) -> frozenset[Permission]:
        return permissions_for(self.user.role)


@lru_cache
def login_rate_limiter() -> SlidingWindowRateLimiter:
    return SlidingWindowRateLimiter(get_settings().login_rate_limit_per_minute)


@lru_cache
def write_rate_limiter() -> SlidingWindowRateLimiter:
    return SlidingWindowRateLimiter(get_settings().write_rate_limit_per_minute)


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def get_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AuthenticationError("Authentication required")
    row = db.execute(
        select(AuthSession, User)
        .join(User, User.id == AuthSession.user_id)
        .where(AuthSession.token_hash == hash_token(credentials.credentials))
    ).first()
    if row is None:
        raise AuthenticationError("Invalid or expired session")
    auth_session, user = row
    if auth_session.revoked_at is not None or auth_session.expires_at <= utcnow() or not user.is_active:
        raise AuthenticationError("Invalid or expired session")
    request.state.user_id = user.id
    return Principal(user=user, session_id=auth_session.id)


def require(permission: Permission) -> Callable[..., Principal]:
    """Dependency factory enforcing a permission (and write rate limits)."""

    def _dependency(request: Request, principal: Principal = Depends(get_principal)) -> Principal:
        if not has_permission(principal.user.role, permission):
            from nemesis.core.database import session_scope
            from nemesis.events.service import EventSeverity, EventType, record_event

            audit_isolated(
                action="authz.denied",
                outcome="denied",
                actor_user_id=principal.user.id,
                client_ip=client_ip(request),
                details={"permission": permission.value, "path": request.url.path, "method": request.method},
            )
            try:
                with session_scope() as s:
                    record_event(
                        s,
                        EventType.SECURITY_ACCESS_DENIED,
                        severity=EventSeverity.WARNING,
                        actor_user_id=principal.user.id,
                        payload={"permission": permission.value, "path": request.url.path},
                    )
            except Exception:  # pragma: no cover
                pass
            raise PermissionDeniedError("You do not have permission to perform this action")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if not write_rate_limiter().allow(str(principal.user.id)):
                raise RateLimitedError("Too many write requests; slow down")
        return principal

    return _dependency
