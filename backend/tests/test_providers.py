"""AI provider configuration and adapter behaviour.

The adapter tests talk to a local FAKE HTTP server (labelled MOCK) to verify
protocol handling and error classification. Real-model behaviour is tested in
test_real_provider.py.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nemesis.brain import errors
from nemesis.brain.adapters import ChatRequest, Message, OllamaAdapter, OpenAICompatibleAdapter, ProviderConfig
from nemesis.brain.structured import extract_json, inline_schema, strip_private_reasoning
from nemesis.cognition.schemas import AgentDecision

P = "/api/v1/providers"


class FakeServer:
    """MOCK HTTP server: behaviour is set per path."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, object, float]] = {}
        self.requests: list[tuple[str, dict, dict]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: D401
                pass

            def _reply(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                outer.requests.append((self.path, dict(self.headers), body))
                status, payload, delay = outer.routes.get(self.path, (404, {"error": "nope"}, 0))
                time.sleep(delay)
                data = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = _reply
            do_POST = _reply

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.httpd.shutdown()


@pytest.fixture
def fake():
    server = FakeServer()
    yield server
    server.close()


def openai(fake, mode="json_schema", timeout=5.0, api_key=None):
    return OpenAICompatibleAdapter(ProviderConfig(kind="openai_compatible", base_url=fake.url + "/v1", api_key=api_key,
                                                  timeout_seconds=timeout, structured_output=mode))


def completion(text, prompt_tokens=11, completion_tokens=7):
    return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": prompt_tokens,
                                                                     "completion_tokens": completion_tokens}}


def test_openai_models_and_chat(fake):
    fake.routes["/v1/models"] = (200, {"data": [{"id": "m1"}, {"id": "m2"}]}, 0)
    fake.routes["/v1/chat/completions"] = (200, completion('{"ok": true}'), 0)
    adapter = openai(fake, api_key="sk-test-not-real")
    assert adapter.list_models() == ["m1", "m2"]
    resp = adapter.chat(ChatRequest(model="m1", messages=[Message("user", "hi")], json_schema={"type": "object"}))
    assert resp.text == '{"ok": true}' and resp.input_tokens == 11 and resp.output_tokens == 7
    path, headers, body = fake.requests[-1]
    assert headers["Authorization"] == "Bearer sk-test-not-real"
    assert body["response_format"]["type"] == "json_schema"


def test_openai_structured_modes(fake):
    fake.routes["/v1/chat/completions"] = (200, completion("{}"), 0)
    openai(fake, mode="json_object_schema").chat(ChatRequest(model="m", messages=[Message("user", "x")],
                                                            json_schema={"type": "object"}))
    assert fake.requests[-1][2]["response_format"] == {"type": "json_object", "schema": {"type": "object"}}
    openai(fake, mode="prompt_only").chat(ChatRequest(model="m", messages=[Message("user", "x")],
                                                     json_schema={"type": "object"}))
    body = fake.requests[-1][2]
    assert "response_format" not in body and "JSON" in body["messages"][0]["content"]


@pytest.mark.parametrize("status,exc,retryable", [
    (401, errors.ProviderAuthError, False),
    (400, errors.ProviderBadRequestError, False),
    (429, errors.ProviderRateLimitedError, True),
    (503, errors.ProviderServerError, True),
])
def test_openai_error_classification(fake, status, exc, retryable):
    fake.routes["/v1/chat/completions"] = (status, {"error": {"message": "boom"}}, 0)
    with pytest.raises(exc) as info:
        openai(fake).chat(ChatRequest(model="m", messages=[Message("user", "x")]))
    assert info.value.retryable is retryable


def test_openai_timeout_and_unreachable(fake):
    fake.routes["/v1/chat/completions"] = (200, completion("late"), 2.0)
    with pytest.raises(errors.ProviderTimeoutError):
        openai(fake, timeout=0.5).chat(ChatRequest(model="m", messages=[Message("user", "x")]))
    dead = OpenAICompatibleAdapter(ProviderConfig(kind="openai_compatible", base_url="http://127.0.0.1:1/v1",
                                                  api_key=None, timeout_seconds=1, structured_output="json_schema"))
    with pytest.raises(errors.ProviderUnavailableError):
        dead.list_models()


def test_openai_malformed_response(fake):
    fake.routes["/v1/chat/completions"] = (200, "this is not json", 0)
    with pytest.raises(errors.ProviderInvalidResponseError):
        openai(fake).chat(ChatRequest(model="m", messages=[Message("user", "x")]))
    fake.routes["/v1/chat/completions"] = (200, {"choices": []}, 0)
    with pytest.raises(errors.ProviderInvalidResponseError):
        openai(fake).chat(ChatRequest(model="m", messages=[Message("user", "x")]))


def test_ollama_adapter(fake):
    fake.routes["/api/tags"] = (200, {"models": [{"name": "qwen3:1.7b"}]}, 0)
    fake.routes["/api/chat"] = (200, {"message": {"content": "{}"}, "prompt_eval_count": 5, "eval_count": 3}, 0)
    adapter = OllamaAdapter(ProviderConfig(kind="ollama", base_url=fake.url, api_key=None, timeout_seconds=5,
                                           structured_output="json_schema"))
    assert adapter.list_models() == ["qwen3:1.7b"]
    resp = adapter.chat(ChatRequest(model="qwen3:1.7b", messages=[Message("user", "x")], json_schema={"type": "object"}))
    assert resp.input_tokens == 5 and fake.requests[-1][2]["format"] == {"type": "object"}
    assert fake.requests[-1][2]["stream"] is False


def test_structured_helpers():
    assert strip_private_reasoning("<think>secret chain</think>{\"a\":1}") == '{"a":1}'
    assert extract_json('Sure! ```json\n{"a": 2}\n``` done') == {"a": 2}
    assert extract_json("<think>x</think>\n{\"b\": [1]}") == {"b": [1]}
    with pytest.raises(ValueError):
        extract_json("no json here")
    schema = inline_schema(AgentDecision)
    assert "$defs" not in json.dumps(schema) and "$ref" not in json.dumps(schema)


# ----------------------------------------------------------------- API


def test_provider_crud_and_secret_handling(client, owner, fake, monkeypatch):
    fake.routes["/v1/models"] = (200, {"data": [{"id": "local-model"}]}, 0)
    fake.routes["/v1/chat/completions"] = (200, completion("ready"), 0)
    monkeypatch.setenv("NEMESIS_PROVIDER_LOCAL_KEY", "super-secret-value")
    resp = client.post(P, json={"name": "local", "kind": "openai_compatible", "base_url": fake.url + "/v1",
                                "api_key_env": "NEMESIS_PROVIDER_LOCAL_KEY"}, headers=owner)
    assert resp.status_code == 201, resp.text
    provider = resp.json()
    assert "super-secret-value" not in resp.text and provider["is_paid"] is False
    test = client.post(f"{P}/{provider['id']}/test", json={}, headers=owner).json()
    assert test["completion_ok"] is True and test["models"] == ["local-model"] and test["sample"] == "ready"
    assert "super-secret-value" not in json.dumps(test)
    assert fake.requests[-1][1]["Authorization"] == "Bearer super-secret-value"
    refreshed = client.get(f"{P}/{provider['id']}", headers=owner).json()
    assert refreshed["status"] == "available" and refreshed["discovered_models"] == ["local-model"]
    models = client.get(f"{P}/{provider['id']}/models", headers=owner).json()
    assert models == {"models": ["local-model"]}
    upd = client.patch(f"{P}/{provider['id']}", json={"default_model": "local-model"}, headers=owner).json()
    assert upd["default_model"] == "local-model"


def test_provider_cannot_reference_application_secrets(client, owner):
    for env in ("NEMESIS_SECRET_KEY", "NEMESIS_DATABASE_URL", "PATH", "HOME"):
        resp = client.post(P, json={"name": f"x{env}", "kind": "openai_compatible", "base_url": "http://localhost:1/v1",
                                    "api_key_env": env}, headers=owner)
        assert resp.status_code == 422, env


def test_provider_write_requires_admin(client, operator):
    assert client.get(P, headers=operator).status_code == 200
    resp = client.post(P, json={"name": "x", "kind": "ollama", "base_url": "http://localhost:11434"}, headers=operator)
    assert resp.status_code == 403


def test_mock_provider_refused_outside_test_mode(client, owner, monkeypatch):
    from nemesis.core.config import get_settings

    monkeypatch.setattr(get_settings(), "allow_mock_provider", False)
    resp = client.post(P, json={"name": "m", "kind": "mock_test", "base_url": "http://mock.invalid"}, headers=owner)
    assert resp.json()["error"]["code"] == "mock_not_allowed"


def test_paid_provider_is_blocked_by_default(client, owner):
    p = client.post(P, json={"name": "paid", "kind": "openai_compatible", "base_url": "https://api.example.com/v1",
                             "default_model": "big", "is_paid": True}, headers=owner).json()
    agent = client.post("/api/v1/agents", json={"name": "Spender", "provider_id": p["id"]}, headers=owner).json()
    resp = client.post(f"/api/v1/agents/{agent['id']}/cycles", headers=owner)
    assert resp.json()["error"]["code"] == "paid_provider_blocked"
    test = client.post(f"{P}/{p['id']}/test", json={}, headers=owner).json()
    assert test["completion_ok"] is False


def test_failed_connection_test_reports_error(client, owner):
    p = client.post(P, json={"name": "dead", "kind": "openai_compatible", "base_url": "http://127.0.0.1:1/v1",
                             "timeout_seconds": 2}, headers=owner).json()
    result = client.post(f"{P}/{p['id']}/test", json={}, headers=owner).json()
    assert result["completion_ok"] is False and result["error_code"] == "provider_unavailable"
    assert client.get(f"{P}/{p['id']}", headers=owner).json()["status"] == "unavailable"
