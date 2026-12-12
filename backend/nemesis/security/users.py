"""User management and session issuing."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.config import get_settings
from nemesis.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from nemesis.core.time import utcnow
from nemesis.domain.enums import UserRole
from nemesis.domain.models import AuthSession, User
from nemesis.events.service import EventSeverity, EventType, record_event
from nemesis.security.passwords import DUMMY_HASH, hash_password, validate_password_strength, verify_password
from nemesis.security.tokens import hash_token, new_token


def create_user(
    session: Session,
    *,
    username: str,
    password: str,
    role: UserRole,
    email: str | None = None,
    actor_user_id: uuid.UUID | None = None,
    actor_type: str = "user",
) -> User:
    validate_password_strength(password)
    if session.scalar(select(User).where(func.lower(User.username) == username.lower())):
        raise ConflictError("Username already exists")
    if email and session.scalar(select(User).where(func.lower(User.email) == email.lower())):
        raise ConflictError("Email already exists")
    user = User(username=username, email=email, password_hash=hash_password(password), role=role.value)
    session.add(user)
    session.flush()
    audit(
        session,
        action="user.create",
        actor_user_id=actor_user_id,
        actor_type=actor_type,
        target_type="user",
        target_id=user.id,
        details={"role": role.value},
    )
    record_event(
        session,
        EventType.USER_CREATED,
        actor_user_id=actor_user_id,
        payload={"user_id": str(user.id), "role": role.value},
    )
    return user


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = session.scalar(select(User).where(func.lower(User.username) == username.lower()))
    if user is None:
        verify_password(password, DUMMY_HASH)  # equalise timing
        return None
    if not verify_password(password, user.password_hash) or not user.is_active:
        return None
    return user


def issue_session(session: Session, user: User) -> tuple[str, AuthSession]:
    token = new_token()
    expires = utcnow() + timedelta(minutes=get_settings().session_ttl_minutes)
    auth_session = AuthSession(user_id=user.id, token_hash=hash_token(token), expires_at=expires)
    user.last_login_at = utcnow()
    session.add(auth_session)
    session.flush()
    return token, auth_session


def revoke_session(session: Session, session_id: uuid.UUID) -> None:
    auth_session = session.get(AuthSession, session_id)
    if auth_session and auth_session.revoked_at is None:
        auth_session.revoked_at = utcnow()


def change_role(session: Session, *, actor: User, target_id: uuid.UUID, new_role: UserRole) -> User:
    target = session.get(User, target_id)
    if target is None:
        raise NotFoundError("User not found")
    if target.id == actor.id:
        raise PermissionDeniedError("Users cannot change their own role")
    old_role = target.role
    if old_role == UserRole.OWNER.value and new_role != UserRole.OWNER:
        owners = session.scalar(
            select(func.count()).select_from(User).where(User.role == UserRole.OWNER.value, User.is_active.is_(True))
        )
        if (owners or 0) <= 1:
            raise ConflictError("Cannot demote the last active owner")
    target.role = new_role.value
    # Revoke the target's sessions so the new permissions apply immediately.
    for auth_session in session.scalars(
        select(AuthSession).where(AuthSession.user_id == target.id, AuthSession.revoked_at.is_(None))
    ):
        auth_session.revoked_at = utcnow()
    audit(
        session,
        action="user.role_change",
        actor_user_id=actor.id,
        target_type="user",
        target_id=target.id,
        details={"from": old_role, "to": new_role.value},
    )
    record_event(
        session,
        EventType.PERMISSION_CHANGED,
        severity=EventSeverity.WARNING,
        actor_user_id=actor.id,
        payload={"user_id": str(target.id), "from": old_role, "to": new_role.value},
    )
    return target
