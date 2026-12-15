"""Inference adapters.

Implemented and tested against a real server:
  * ``OpenAICompatibleAdapter`` — /v1/chat/completions, /v1/models
    (llama.cpp / llama-cpp-python, vLLM, LM Studio, Ollama's /v1, OpenAI-style APIs)

Implemented, tested only with recorded HTTP fixtures (no Ollama daemon available):
  * ``OllamaAdapter`` — /api/chat, /api/tags

Test-only:
  * ``MockTestAdapter`` — deterministic scripted responses; refused unless
    NEMESIS_ALLOW_MOCK_PROVIDER=true AND NEMESIS_ENV=test.

Future adapters (OmniRoute, OpenClaw, OpenHands) implement the same interface.
"""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from nemesis.brain.errors import (
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderError,
    ProviderInvalidResponseError,
    ProviderRateLimitedError,
    ProviderServerError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

ADAPTER_VERSION = "1.0"


@dataclass(frozen=True)
class Message:
    role: str  # system | user | assistant
    content: str


@dataclass(frozen=True)
class ChatRequest:
    model: str
    messages: Sequence[Message]
    max_tokens: int = 512
    temperature: float = 0.3
    json_schema: dict[str, Any] | None = None


@dataclass
class ChatResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    model: str = ""
    raw_finish_reason: str | None = None
    usage_reported: bool = False


@dataclass
class ProviderConfig:
    kind: str
    base_url: str
    api_key: str | None = None
    timeout_seconds: float = 120.0
    structured_output: str = "json_schema"  # json_schema | json_object_schema | prompt_only
    extra_headers: dict[str, str] = field(default_factory=dict)


def schema_instruction(schema: dict[str, Any]) -> str:
    return "Reply with one JSON object (no prose) matching this JSON schema:\n" + json.dumps(schema, separators=(",", ":"))


class Adapter:
    kind = "base"

    def __init__(self, config: ProviderConfig) -> None:
        self.config = config

    def list_models(self) -> list[str]:  # pragma: no cover - interface
        raise NotImplementedError

    def chat(self, request: ChatRequest) -> ChatResponse:  # pragma: no cover - interface
        raise NotImplementedError

    # ------------------------------------------------------------------ http

    def _http(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        url = self.config.base_url.rstrip("/") + path
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Accept": "application/json", **self.config.extra_headers}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout_seconds) as resp:  # noqa: S310 - admin-configured URL
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode("utf-8", "replace")
            raise classify_http_error(exc.code, detail) from None
        except (TimeoutError, socket.timeout) as exc:
            raise ProviderTimeoutError(f"Provider timed out after {self.config.timeout_seconds}s") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise ProviderTimeoutError(f"Provider timed out after {self.config.timeout_seconds}s") from exc
            raise ProviderUnavailableError(f"Provider unreachable: {exc.reason}") from exc
        except (ConnectionError, OSError) as exc:
            raise ProviderUnavailableError(f"Provider unreachable: {exc}") from exc
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProviderInvalidResponseError("Provider returned non-JSON response") from exc


def classify_http_error(status: int, detail: str = "") -> ProviderError:
    short = detail.strip().replace("\n", " ")[:200]
    if status in (401, 403):
        return ProviderAuthError(f"Provider rejected credentials (HTTP {status})")
    if status == 404:
        return ProviderBadRequestError(f"Endpoint or model not found (HTTP 404): {short}")
    if status == 429:
        return ProviderRateLimitedError("Provider rate limit reached (HTTP 429)")
    if 400 <= status < 500:
        return ProviderBadRequestError(f"Provider rejected request (HTTP {status}): {short}")
    return ProviderServerError(f"Provider server error (HTTP {status}): {short}")


class OpenAICompatibleAdapter(Adapter):
    kind = "openai_compatible"

    def list_models(self) -> list[str]:
        body = self._http("GET", "/models")
        try:
            return sorted(str(m["id"]) for m in body.get("data", []))
        except (AttributeError, KeyError, TypeError) as exc:
            raise ProviderInvalidResponseError("Unexpected /models response") from exc

    def chat(self, request: ChatRequest) -> ChatResponse:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "stream": False,
        }
        if request.json_schema is not None:
            mode = self.config.structured_output
            if mode == "json_schema":
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "nemesis_output", "schema": request.json_schema, "strict": True},
                }
            elif mode == "json_object_schema":  # llama-cpp-python style
                payload["response_format"] = {"type": "json_object", "schema": request.json_schema}
            else:  # prompt_only: describe the schema in text; output is still strictly validated
                payload["messages"].insert(0, {"role": "system", "content": schema_instruction(request.json_schema)})
        started = time.perf_counter()
        body = self._http("POST", "/chat/completions", payload)
        latency = int((time.perf_counter() - started) * 1000)
        try:
            choice = body["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderInvalidResponseError("Unexpected chat completion response") from exc
        usage = body.get("usage") or {}
        return ChatResponse(
            text=text,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=latency,
            model=str(body.get("model") or request.model),
            raw_finish_reason=choice.get("finish_reason"),
            usage_reported=bool(usage),
        )


class OllamaAdapter(Adapter):
    kind = "ollama"

    def list_models(self) -> list[str]:
        body = self._http("GET", "/api/tags")
        try:
            return sorted(str(m["name"]) for m in body.get("models", []))
        except (AttributeError, KeyError, TypeError) as exc:
            raise ProviderInvalidResponseError("Unexpected /api/tags response") from exc

    def chat(self, request: ChatRequest) -> ChatResponse:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "stream": False,
            "options": {"temperature": request.temperature, "num_predict": request.max_tokens},
        }
        if request.json_schema is not None and self.config.structured_output != "prompt_only":
            payload["format"] = request.json_schema
        elif request.json_schema is not None:
            payload["messages"].insert(0, {"role": "system", "content": schema_instruction(request.json_schema)})
        started = time.perf_counter()
        body = self._http("POST", "/api/chat", payload)
        latency = int((time.perf_counter() - started) * 1000)
        try:
            text = body["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise ProviderInvalidResponseError("Unexpected /api/chat response") from exc
        return ChatResponse(
            text=text or "",
            input_tokens=int(body.get("prompt_eval_count") or 0),
            output_tokens=int(body.get("eval_count") or 0),
            latency_ms=latency,
            model=str(body.get("model") or request.model),
            raw_finish_reason=body.get("done_reason"),
            usage_reported="eval_count" in body,
        )


class MockTestAdapter(Adapter):
    """MOCK — for labelled automated tests only. Never real intelligence.

    Responses come from ``MockTestAdapter.script``: a callable receiving the
    request and returning response text (or raising a ProviderError).
    """

    kind = "mock_test"
    script: Callable[[ChatRequest], str] | None = None
    calls: list[ChatRequest] = []

    def list_models(self) -> list[str]:
        return ["mock-model"]

    def chat(self, request: ChatRequest) -> ChatResponse:
        MockTestAdapter.calls.append(request)
        if MockTestAdapter.script is None:
            raise ProviderUnavailableError("Mock provider has no script")
        text = MockTestAdapter.script(request)
        return ChatResponse(text=text, input_tokens=10, output_tokens=len(text) // 4, latency_ms=1, model=request.model)


class OmniRouteAdapter(OpenAICompatibleAdapter):
    """OmniRoute gateway (https://github.com/cheaper-inference/OmniRoute): OpenAI-compatible
    ``/v1`` surface (default http://localhost:20128/v1). NEMESIS never assumes that a routed
    model is free: cost classification stays an explicit owner decision on the provider."""

    kind = "omniroute"

    def model_metadata(self) -> list[dict[str, Any]]:
        body = self._http("GET", "/models")
        out = []
        for m in body.get("data", []) if isinstance(body, dict) else []:
            if isinstance(m, dict) and "id" in m:
                out.append({k: m[k] for k in ("id", "owned_by", "object", "created", "context_length", "pricing",
                                              "capabilities", "provider") if k in m})
        return out


ADAPTERS: dict[str, type[Adapter]] = {
    OpenAICompatibleAdapter.kind: OpenAICompatibleAdapter,
    OmniRouteAdapter.kind: OmniRouteAdapter,
    OllamaAdapter.kind: OllamaAdapter,
    MockTestAdapter.kind: MockTestAdapter,
}


def build_adapter(kind: str, base_url: str, *, api_key_env: str | None, timeout: float, structured_output: str) -> Adapter:
    cls = ADAPTERS.get(kind)
    if cls is None:
        raise ProviderError(f"Unknown provider kind '{kind}'")
    api_key = os.environ.get(api_key_env) if api_key_env else None
    return cls(ProviderConfig(kind=kind, base_url=base_url, api_key=api_key, timeout_seconds=timeout,
                              structured_output=structured_output))
