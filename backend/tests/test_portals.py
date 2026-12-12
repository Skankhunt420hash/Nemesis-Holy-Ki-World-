P = "/api/v1/portals"


def world(client, headers, name):
    return client.post("/api/v1/worlds", json={"name": name}, headers=headers).json()["id"]


def test_register_and_list_portal(client, operator, viewer):
    a, b = world(client, operator, "A"), world(client, operator, "B")
    resp = client.post(P, json={"source_world_id": a, "target_world_id": b}, headers=operator)
    assert resp.status_code == 201, resp.text
    portal = resp.json()
    assert portal["name"] == "A <-> B" and portal["bidirectional"] and portal["status"] == "active"
    assert [p["id"] for p in client.get(P, headers=viewer).json()] == [portal["id"]]
    assert [p["id"] for p in client.get(f"/api/v1/worlds/{b}/portals", headers=viewer).json()] == [portal["id"]]


def test_portal_to_self_rejected(client, operator):
    a = world(client, operator, "A")
    resp = client.post(P, json={"source_world_id": a, "target_world_id": a}, headers=operator)
    assert resp.status_code == 422


def test_portal_to_missing_world_rejected(client, operator):
    a = world(client, operator, "A")
    missing = "00000000-0000-0000-0000-000000000001"
    resp = client.post(P, json={"source_world_id": a, "target_world_id": missing}, headers=operator)
    assert resp.status_code == 404
    assert resp.json()["error"]["details"]["missing_world_ids"] == [missing]


def test_duplicate_and_reverse_portal_rejected(client, operator):
    a, b = world(client, operator, "A"), world(client, operator, "B")
    assert client.post(P, json={"source_world_id": a, "target_world_id": b}, headers=operator).status_code == 201
    assert client.post(P, json={"source_world_id": a, "target_world_id": b}, headers=operator).status_code == 409
    # reverse direction of a bidirectional portal is the same connection
    assert client.post(P, json={"source_world_id": b, "target_world_id": a}, headers=operator).status_code == 409


def test_one_way_portals_in_both_directions_allowed(client, operator):
    a, b = world(client, operator, "A"), world(client, operator, "B")
    one = {"source_world_id": a, "target_world_id": b, "bidirectional": False}
    two = {"source_world_id": b, "target_world_id": a, "bidirectional": False}
    assert client.post(P, json=one, headers=operator).status_code == 201
    assert client.post(P, json=two, headers=operator).status_code == 201


def test_invalid_portal_payloads(client, operator):
    for payload in [{}, {"source_world_id": "x", "target_world_id": "y"}, {"source_world_id": None}]:
        assert client.post(P, json=payload, headers=operator).status_code == 422


def test_viewer_cannot_register_portal(client, operator, viewer):
    a, b = world(client, operator, "A"), world(client, operator, "B")
    assert client.post(P, json={"source_world_id": a, "target_world_id": b}, headers=viewer).status_code == 403


def test_portal_event_recorded_for_both_worlds(client, operator):
    a, b = world(client, operator, "A"), world(client, operator, "B")
    client.post(P, json={"source_world_id": a, "target_world_id": b}, headers=operator)
    for w in (a, b):
        items = client.get(f"/api/v1/events?world_id={w}&event_type=portal.registered", headers=operator).json()["items"]
        assert len(items) == 1


def test_portal_limit(client, operator, monkeypatch):
    from nemesis.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_portals_per_world", 1)
    a, b, c = (world(client, operator, n) for n in "ABC")
    assert client.post(P, json={"source_world_id": a, "target_world_id": b}, headers=operator).status_code == 201
    resp = client.post(P, json={"source_world_id": a, "target_world_id": c}, headers=operator)
    assert resp.status_code == 422
