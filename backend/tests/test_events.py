from nemesis.core.database import session_scope
from nemesis.events.service import EventType, record_event, subscribe


def test_cursor_polling(client, operator):
    for i in range(3):
        client.post("/api/v1/worlds", json={"name": f"W{i}"}, headers=operator)
    first = client.get("/api/v1/events?after_id=0&limit=2&event_type=world.created", headers=operator).json()
    assert len(first["items"]) == 2
    assert first["items"][0]["id"] < first["items"][1]["id"]
    second = client.get(
        f"/api/v1/events?after_id={first['next_after_id']}&event_type=world.created", headers=operator
    ).json()
    assert len(second["items"]) == 1


def test_events_require_auth(client):
    assert client.get("/api/v1/events").status_code == 401


def test_subscribers_notified_only_after_commit():
    received = []
    unsubscribe = subscribe(received.append)
    try:
        try:
            with session_scope() as s:
                record_event(s, EventType.WORLD_CREATED, payload={"n": 1})
                s.flush()
                raise RuntimeError("rollback")
        except RuntimeError:
            pass
        assert received == []
        with session_scope() as s:
            record_event(s, EventType.WORLD_CREATED, payload={"n": 2})
        assert [e["payload"] for e in received] == [{"n": 2}]
    finally:
        unsubscribe()


def test_failed_login_creates_security_event(client, owner):
    client.post("/api/v1/auth/login", json={"username": "owner_elij", "password": "bad-password-123"})
    items = client.get("/api/v1/events?event_type=security.login_failed", headers=owner).json()["items"]
    assert len(items) == 1 and items[0]["severity"] == "warning"


def test_access_denied_creates_security_event(client, viewer, owner):
    client.post("/api/v1/worlds", json={"name": "x"}, headers=viewer)
    items = client.get("/api/v1/events?event_type=security.access_denied", headers=owner).json()["items"]
    assert len(items) == 1
