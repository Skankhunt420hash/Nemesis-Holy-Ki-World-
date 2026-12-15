from nemesis import __version__


def test_health(client):
    resp = client.get("/api/v1/system/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ready_reports_database_and_migrations(client):
    resp = client.get("/api/v1/system/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["ok"] is True
    assert body["checks"]["migrations"]["revision"] == "0003_capability_engine"


def test_version(client):
    body = client.get("/api/v1/system/version").json()
    assert body["version"] == __version__
    assert body["phase"] == "03"


def test_request_id_and_security_headers(client):
    resp = client.get("/api/v1/system/health", headers={"X-Request-ID": "abc123"})
    assert resp.headers["X-Request-ID"] == "abc123"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"


def test_unknown_route_uses_structured_error(client):
    resp = client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    err = resp.json()["error"]
    assert err["code"] == "not_found"
    assert err["request_id"]


def test_settings_requires_auth(client):
    assert client.get("/api/v1/system/settings").status_code == 401


def test_settings_shows_safety_defaults(client, viewer):
    body = client.get("/api/v1/system/settings", headers=viewer).json()
    assert body["external_execution_enabled"] is False
    assert body["paid_services_enabled"] is False
    assert body["agent_runtime_available"] is True  # Phase 02 cognitive runtime
    assert body["allow_mock_provider"] is True  # only because the test environment enables it


def test_openapi_docs_available(client):
    assert client.get("/api/openapi.json").status_code == 200


def test_internal_errors_are_safe_and_recorded(client, owner, monkeypatch):
    from nemesis.worlds import service

    def boom(*args, **kwargs):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(service, "list_worlds", boom)
    with __import__("fastapi.testclient", fromlist=["TestClient"]).TestClient(
        client.app, raise_server_exceptions=False
    ) as c:
        resp = c.get("/api/v1/worlds", headers=owner)
    assert resp.status_code == 500
    assert "secret internal detail" not in resp.text
    assert resp.json()["error"]["code"] == "internal_error"
    events = client.get("/api/v1/events?event_type=system.error", headers=owner).json()["items"]
    assert events and events[0]["payload"]["error_type"] == "RuntimeError"
