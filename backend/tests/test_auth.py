from datetime import timedelta

from sqlalchemy import select, update

from nemesis.core.database import session_scope
from nemesis.core.time import utcnow
from nemesis.domain.enums import UserRole
from nemesis.domain.models import AuditLog, AuthSession, User
from nemesis.security import deps
from nemesis.security.passwords import hash_password, verify_password
from tests.conftest import PASSWORD, login, make_user


def test_password_hashing():
    encoded = hash_password("Some-Long-Password-1")
    assert "Some-Long-Password-1" not in encoded
    assert verify_password("Some-Long-Password-1", encoded)
    assert not verify_password("wrong-password-xx", encoded)
    assert not verify_password("x", "garbage")


def test_login_and_me(client):
    make_user("alice", UserRole.OPERATOR)
    headers = login(client, "alice")
    body = client.get("/api/v1/auth/me", headers=headers).json()
    assert body["user"]["username"] == "alice"
    assert "worlds:write" in body["permissions"]
    assert "users:manage_roles" not in body["permissions"]


def test_token_is_not_stored_in_plaintext(client):
    make_user("alice", UserRole.VIEWER)
    token = login(client, "alice")["Authorization"].split()[1]
    with session_scope() as s:
        stored = s.scalars(select(AuthSession.token_hash)).all()
    assert token not in stored and len(stored) == 1


def test_wrong_password_rejected_and_audited(client):
    make_user("alice", UserRole.VIEWER)
    resp = client.post("/api/v1/auth/login", json={"username": "alice", "password": "nope-nope-nope"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "not_authenticated"
    with session_scope() as s:
        entry = s.scalar(select(AuditLog).where(AuditLog.action == "auth.login"))
        assert entry is not None and entry.outcome == "denied"


def test_unknown_user_rejected(client):
    resp = client.post("/api/v1/auth/login", json={"username": "ghost", "password": PASSWORD})
    assert resp.status_code == 401


def test_inactive_user_rejected(client):
    make_user("alice", UserRole.VIEWER)
    with session_scope() as s:
        s.execute(update(User).values(is_active=False))
    resp = client.post("/api/v1/auth/login", json={"username": "alice", "password": PASSWORD})
    assert resp.status_code == 401


def test_missing_and_invalid_tokens(client):
    assert client.get("/api/v1/worlds").status_code == 401
    assert client.get("/api/v1/worlds", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.get("/api/v1/worlds", headers={"Authorization": "Basic abc"}).status_code == 401


def test_logout_revokes_session(client, viewer):
    assert client.post("/api/v1/auth/logout", headers=viewer).status_code == 204
    assert client.get("/api/v1/auth/me", headers=viewer).status_code == 401


def test_expired_session_rejected(client, viewer):
    with session_scope() as s:
        s.execute(update(AuthSession).values(expires_at=utcnow() - timedelta(minutes=1)))
    assert client.get("/api/v1/auth/me", headers=viewer).status_code == 401


def test_viewer_cannot_write_and_denial_is_audited(client, viewer):
    resp = client.post("/api/v1/worlds", json={"name": "Nope"}, headers=viewer)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "permission_denied"
    with session_scope() as s:
        entry = s.scalar(select(AuditLog).where(AuditLog.action == "authz.denied"))
        assert entry is not None and entry.details["permission"] == "worlds:write"


def test_admin_endpoints_require_authentication(client):
    assert client.get("/api/v1/admin/users").status_code == 401
    assert client.get("/api/v1/admin/audit").status_code == 401
    assert client.post("/api/v1/admin/emergency-stop", json={"reason": "x"}).status_code == 401


def test_operator_cannot_access_admin(client, operator):
    assert client.get("/api/v1/admin/audit", headers=operator).status_code == 403
    assert client.get("/api/v1/admin/users", headers=operator).status_code == 403


def test_owner_reads_audit_log(client, owner):
    entries = client.get("/api/v1/admin/audit", headers=owner).json()
    assert any(e["action"] == "auth.login" and e["outcome"] == "success" for e in entries)


def test_admin_creates_user_but_not_owner(client):
    make_user("admin1", UserRole.ADMIN)
    headers = login(client, "admin1")
    ok = client.post(
        "/api/v1/admin/users", json={"username": "bob", "password": PASSWORD, "role": "operator"}, headers=headers
    )
    assert ok.status_code == 201
    denied = client.post(
        "/api/v1/admin/users", json={"username": "eve", "password": PASSWORD, "role": "owner"}, headers=headers
    )
    assert denied.status_code == 403


def test_weak_password_rejected(client, owner):
    resp = client.post(
        "/api/v1/admin/users", json={"username": "bob", "password": "aaaaaaaaaaaaaa", "role": "viewer"}, headers=owner
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "weak_password"


def test_duplicate_username_rejected(client, owner):
    payload = {"username": "OWNER_ELIJ", "password": PASSWORD, "role": "viewer"}
    assert client.post("/api/v1/admin/users", json=payload, headers=owner).status_code == 409


def test_role_change_revokes_sessions_and_records_event(client, owner):
    make_user("bob", UserRole.VIEWER)
    bob = login(client, "bob")
    bob_id = client.get("/api/v1/auth/me", headers=bob).json()["user"]["id"]
    resp = client.put(f"/api/v1/admin/users/{bob_id}/role", json={"role": "operator"}, headers=owner)
    assert resp.status_code == 200 and resp.json()["role"] == "operator"
    assert client.get("/api/v1/auth/me", headers=bob).status_code == 401
    events = client.get("/api/v1/events?event_type=security.permission_changed", headers=owner).json()["items"]
    assert events[0]["payload"] == {"user_id": bob_id, "from": "viewer", "to": "operator"}


def test_cannot_change_own_role_or_demote_last_owner(client, owner):
    me = client.get("/api/v1/auth/me", headers=owner).json()["user"]["id"]
    assert client.put(f"/api/v1/admin/users/{me}/role", json={"role": "viewer"}, headers=owner).status_code == 403
    make_user("owner2", UserRole.OWNER)
    other = login(client, "owner2")
    # owner2 demotes owner_elij -> allowed (two owners exist)
    assert client.put(f"/api/v1/admin/users/{me}/role", json={"role": "admin"}, headers=other).status_code == 200


def test_last_owner_cannot_be_demoted(client):
    from nemesis.core.errors import ConflictError
    from nemesis.security.users import change_role

    make_user("owner_a", UserRole.OWNER)
    make_user("admin_b", UserRole.ADMIN)
    with session_scope() as s:
        owner_a = s.scalar(select(User).where(User.username == "owner_a"))
        admin_b = s.scalar(select(User).where(User.username == "admin_b"))
        try:
            change_role(s, actor=admin_b, target_id=owner_a.id, new_role=UserRole.ADMIN)
            raise AssertionError("expected ConflictError")
        except ConflictError:
            pass


def test_login_rate_limit(client):
    make_user("alice", UserRole.VIEWER)
    deps.login_rate_limiter().limit = 3
    for _ in range(3):
        client.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong-password-1"})
    resp = client.post("/api/v1/auth/login", json={"username": "alice", "password": PASSWORD})
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "rate_limited"


def test_extra_fields_rejected(client):
    resp = client.post("/api/v1/auth/login", json={"username": "a", "password": "b", "admin": True})
    assert resp.status_code == 422
