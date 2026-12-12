from sqlalchemy import select

from nemesis.core.database import session_scope
from nemesis.domain.models import AuditLog, World
from nemesis.fixtures.genesis import ensure_genesis_c63
from tests.conftest import reset_engine

W = "/api/v1/worlds"


def create(client, headers, **payload):
    payload.setdefault("name", "Test World")
    resp = client.post(W, json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_world_assigns_identifiers_and_defaults(client, operator):
    world = create(client, operator, name="Aurora Prime", config={"gravity": 3.7, "climate": "arid"})
    assert world["slug"] == "aurora-prime"
    assert len(world["id"]) == 36
    assert world["version"] == 1
    assert world["config"]["gravity"] == 3.7
    assert world["config"]["day_length_hours"] == 24.0
    assert world["is_dev_fixture"] is False
    assert len(world["dimensions"]) == 1
    dim = world["dimensions"][0]
    assert dim["is_primary"] and dim["designation"].startswith("D-")


def test_custom_slug_designation_and_coordinates(client, operator):
    world = create(
        client,
        operator,
        name="Custom",
        slug="custom-world",
        primary_dimension={"designation": "X-1", "coordinates": {"x": 1, "y": 2, "z": 3, "w": 4}},
    )
    assert world["slug"] == "custom-world"
    assert world["dimensions"][0]["designation"] == "X-1"
    assert world["dimensions"][0]["coordinates"] == {"x": 1.0, "y": 2.0, "z": 3.0, "w": 4.0}


def test_duplicate_slug_and_designation_conflict(client, operator):
    create(client, operator, slug="dup", primary_dimension={"designation": "Z-9"})
    assert client.post(W, json={"name": "a", "slug": "dup"}, headers=operator).status_code == 409
    resp = client.post(W, json={"name": "b", "primary_dimension": {"designation": "Z-9"}}, headers=operator)
    assert resp.status_code == 409


def test_auto_slug_is_unique(client, operator):
    a = create(client, operator, name="Same Name")
    b = create(client, operator, name="Same Name")
    assert a["slug"] != b["slug"]


def test_invalid_input_rejected(client, operator):
    bad_payloads = [
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 121},
        {"name": "ok", "slug": "Bad Slug"},
        {"name": "ok", "config": {"gravity": -1}},
        {"name": "ok", "config": {"climate": "lava-ocean"}},
        {"name": "ok", "config": {"unknown_field": 1}},
        {"name": "ok", "primary_dimension": {"designation": "lowercase"}},
        {"name": "ok", "status": "exploding"},
        {"name": "ok", "owner_user_id": "00000000-0000-0000-0000-000000000000"},
    ]
    for payload in bad_payloads:
        resp = client.post(W, json=payload, headers=operator)
        assert resp.status_code == 422, (payload, resp.text)
        assert resp.json()["error"]["code"] == "validation_error"


def test_list_and_get(client, viewer, operator):
    a = create(client, operator, name="One")
    create(client, operator, name="Two")
    resp = client.get(W, headers=viewer)
    assert resp.status_code == 200
    assert resp.headers["X-Total-Count"] == "2"
    assert [w["name"] for w in resp.json()] == ["One", "Two"]
    detail = client.get(f"{W}/{a['id']}", headers=viewer).json()
    assert detail["name"] == "One" and detail["config"]["gravity"] == 9.81


def test_get_missing_world(client, viewer):
    assert client.get(f"{W}/00000000-0000-0000-0000-000000000000", headers=viewer).status_code == 404
    assert client.get(f"{W}/not-a-uuid", headers=viewer).status_code == 422


def test_update_merges_config_and_bumps_version(client, operator):
    w = create(client, operator, config={"gravity": 5, "seed": 7})
    resp = client.patch(
        f"{W}/{w['id']}", json={"name": "Renamed", "status": "active", "config": {"time_scale": 4}}, headers=operator
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "Renamed" and body["status"] == "active"
    assert body["config"]["time_scale"] == 4 and body["config"]["gravity"] == 5 and body["config"]["seed"] == 7
    assert body["version"] == 2


def test_noop_update_keeps_version(client, operator):
    w = create(client, operator, config={"gravity": 5})
    body = client.patch(f"{W}/{w['id']}", json={"config": {"gravity": 5}}, headers=operator).json()
    assert body["version"] == 1


def test_update_version_conflict(client, operator):
    w = create(client, operator)
    client.patch(f"{W}/{w['id']}", json={"name": "v2"}, headers=operator)
    resp = client.patch(f"{W}/{w['id']}", json={"name": "stale", "expected_version": 1}, headers=operator)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "version_conflict"


def test_update_invalid_rejected(client, operator):
    w = create(client, operator)
    assert client.patch(f"{W}/{w['id']}", json={"config": {"gravity": 9999}}, headers=operator).status_code == 422
    assert client.patch(f"{W}/{w['id']}", json={"slug": "nope"}, headers=operator).status_code == 422


def test_viewer_cannot_update(client, operator, viewer):
    w = create(client, operator)
    assert client.patch(f"{W}/{w['id']}", json={"name": "x"}, headers=viewer).status_code == 403


def test_world_events_and_audit(client, operator):
    w = create(client, operator)
    client.patch(f"{W}/{w['id']}", json={"config": {"gravity": 1.6}}, headers=operator)
    events = client.get(f"/api/v1/events?world_id={w['id']}", headers=operator).json()["items"]
    types = [e["event_type"] for e in events]
    assert types == ["world.updated", "world.created"]
    assert events[0]["payload"]["changes"]["config"]["gravity"] == [9.81, 1.6]
    with session_scope() as s:
        actions = set(s.scalars(select(AuditLog.action)))
    assert {"world.create", "world.update"} <= actions


def test_data_persists_after_restart(client, operator):
    w = create(client, operator, name="Persistent", config={"gravity": 2.5})
    reset_engine()
    from fastapi.testclient import TestClient

    from nemesis.main import create_app

    with TestClient(create_app()) as fresh:
        body = fresh.get(f"{W}/{w['id']}", headers=operator).json()
    assert body["name"] == "Persistent" and body["config"]["gravity"] == 2.5


def test_world_limit(client, operator, monkeypatch):
    from nemesis.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_worlds", 1)
    create(client, operator)
    resp = client.post(W, json={"name": "too many"}, headers=operator)
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "limit_exceeded"


def test_genesis_fixture_is_labelled_and_idempotent():
    with session_scope() as s:
        world, created = ensure_genesis_c63(s)
        assert created and world.is_dev_fixture
        assert world.dimensions[0].designation == "C-63"
        assert "DEVELOPMENT FIXTURE" in world.description
    with session_scope() as s:
        _, created_again = ensure_genesis_c63(s)
        assert not created_again
        assert len(s.scalars(select(World)).all()) == 1
