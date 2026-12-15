"""Adapters for owner-configured external services.

Every adapter talks to a REAL endpoint configured by the owner; nothing is
simulated. ``probe()`` performs a kind-specific check that only succeeds when
the remote answers with that product's genuine API shape — that is what moves
an integration to ``live_verified``.

API shapes were taken from the upstream projects (verified 2026-12-14):
* OpenHands agent-server 1.70.x: ``GET /alive``, ``GET /server_info``
  (``version``), ``POST /api/conversations`` (``agent_settings.llm``,
  ``workspace.working_dir``, ``initial_message``), ``POST
  /api/conversations/{id}/pause``, ``GET /api/conversations/{id}``,
  ``GET /api/conversations/{id}/events/search``; header ``X-Session-API-Key``.
* OpenClaw gateway: ``POST /tools/invoke`` ``{tool, action?, args, sessionKey?,
  dryRun?}`` with ``Authorization: Bearer`` → ``{ok, result}`` / ``{ok:false,
  error}``; 404 when a tool is not allowed by policy.
* ComfyUI: ``GET /system_stats``, ``GET /object_info``, ``POST /prompt``,
  ``GET /history/{id}``, ``GET /view``, ``POST /interrupt``.
* SearXNG: ``GET /search?q=..&format=json`` (JSON format must be enabled).
"""

from __future__ import annotations

import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

from nemesis.integrations import http

# OpenClaw tools NEMESIS will never invoke, in addition to the gateway's own HTTP deny list.
OPENCLAW_DENIED_TOOLS = frozenset({"exec", "spawn", "shell", "fs_write", "fs_delete", "fs_move", "apply_patch",
                                   "sessions_spawn", "sessions_send", "cron", "gateway", "nodes", "browser",
                                   "process", "write", "edit"})
OPENHANDS_SUPPORTED_MAJOR = 1


@dataclass
class ProbeResult:
    ok: bool
    verified: bool = False
    latency_ms: int = 0
    version: dict[str, Any] = field(default_factory=dict)
    compatibility: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


class Adapter:
    kind = ""

    def __init__(self, base_url: str, api_key_env: str | None, config: dict[str, Any], timeout: float) -> None:
        self.base = base_url.rstrip("/")
        self.key = http.api_key(api_key_env)
        self.config = config
        self.timeout = timeout

    def headers(self) -> dict[str, str]:
        return {"Accept": "application/json"}

    def get(self, path: str, **params: Any) -> tuple[int | None, Any, str | None, int]:
        url = self.base + path + (("?" + urllib.parse.urlencode(params)) if params else "")
        return http.get_json(url, timeout=self.timeout, headers=self.headers())

    def post(self, path: str, payload: Any) -> tuple[int | None, Any, str | None, int]:
        return http.post_json(self.base + path, payload, timeout=self.timeout,
                              headers={**self.headers(), "Content-Type": "application/json"})

    def probe(self) -> ProbeResult:  # pragma: no cover - abstract
        raise NotImplementedError


class OpenHandsAdapter(Adapter):
    kind = "openhands"

    def headers(self) -> dict[str, str]:
        h = super().headers()
        if self.key:
            h["X-Session-API-Key"] = self.key
        return h

    def probe(self) -> ProbeResult:
        status, body, err, ms = self.get("/server_info")
        if status != 200 or not isinstance(body, dict) or "version" not in body:
            return ProbeResult(False, latency_ms=ms, error=err or f"unexpected /server_info response (HTTP {status})")
        version = str(body.get("version"))
        try:
            major = int(version.split(".")[0])
        except ValueError:
            major = -1
        compatible = major == OPENHANDS_SUPPORTED_MAJOR
        return ProbeResult(True, verified=compatible, latency_ms=ms,
                           version={"version": version, "sdk_version": body.get("sdk_version")},
                           compatibility={"supported_major": OPENHANDS_SUPPORTED_MAJOR, "compatible": compatible,
                                          "note": "" if compatible else "untested agent-server major version"})

    def start_task(self, task: str, working_dir: str) -> dict[str, Any]:
        llm: dict[str, Any] = {"usage_id": "nemesis", "model": self.config.get("llm_model", "")}
        if self.config.get("llm_base_url"):
            llm["base_url"] = self.config["llm_base_url"]
        llm_key = http.api_key(self.config.get("llm_api_key_env"))
        if llm_key:
            llm["api_key"] = llm_key
        if not llm["model"]:
            raise ValueError("OpenHands integration needs config.llm_model")
        payload = {"agent_settings": {"llm": llm}, "workspace": {"working_dir": working_dir},
                   "initial_message": {"role": "user", "content": [{"type": "text", "text": task}]}}
        status, body, err, ms = self.post("/api/conversations", payload)
        if status not in (200, 201) or not isinstance(body, dict) or "id" not in body:
            raise RuntimeError(err or f"OpenHands refused the task (HTTP {status}): {str(body)[:300]}")
        return {"conversation_id": str(body["id"]), "status": body.get("execution_status"), "latency_ms": ms}

    def status(self, conversation_id: str) -> dict[str, Any]:
        status, body, err, _ = self.get(f"/api/conversations/{urllib.parse.quote(conversation_id)}")
        if status != 200 or not isinstance(body, dict):
            raise RuntimeError(err or f"HTTP {status}")
        return {"conversation_id": conversation_id, "status": body.get("execution_status"),
                "title": body.get("title")}

    def events(self, conversation_id: str, limit: int = 50) -> list[Any]:
        status, body, err, _ = self.get(f"/api/conversations/{urllib.parse.quote(conversation_id)}/events/search",
                                        limit=limit)
        if status != 200 or not isinstance(body, dict):
            raise RuntimeError(err or f"HTTP {status}")
        return list(body.get("items") or [])[:limit]

    def pause(self, conversation_id: str) -> bool:
        status, _, _, _ = self.post(f"/api/conversations/{urllib.parse.quote(conversation_id)}/pause", {})
        return status in (200, 204)


class OpenClawAdapter(Adapter):
    kind = "openclaw"

    def headers(self) -> dict[str, str]:
        h = super().headers()
        if self.key:
            h["Authorization"] = f"Bearer {self.key}"
        return h

    def invoke(self, tool: str, args: dict[str, Any], *, action: str | None = None, dry_run: bool = False
               ) -> tuple[int | None, Any, str | None, int]:
        if tool in OPENCLAW_DENIED_TOOLS:
            raise PermissionError(f"OpenClaw tool '{tool}' is never invoked by NEMESIS")
        payload: dict[str, Any] = {"tool": tool, "args": args, "dryRun": dry_run}
        if action:
            payload["action"] = action
        if self.config.get("session_key"):
            payload["sessionKey"] = self.config["session_key"]
        return self.post("/tools/invoke", payload)

    def probe(self) -> ProbeResult:
        # A dry-run of a read-only tool: the gateway answers {ok: ...} JSON if it is a real OpenClaw gateway.
        tool = self.config.get("probe_tool", "sessions_list")
        status, body, err, ms = self.invoke(tool, {}, dry_run=True)
        genuine = isinstance(body, dict) and "ok" in body
        if not genuine:
            return ProbeResult(False, latency_ms=ms, error=err or f"not an OpenClaw gateway response (HTTP {status})")
        return ProbeResult(True, verified=bool(body.get("ok")), latency_ms=ms,
                           version={"gateway": "openclaw"},
                           compatibility={"tools_invoke": True, "probe_tool": tool, "probe_ok": bool(body.get("ok"))},
                           detail={"error": body.get("error")})


class ComfyUIAdapter(Adapter):
    kind = "comfyui"

    def probe(self) -> ProbeResult:
        status, body, err, ms = self.get("/system_stats")
        if status != 200 or not isinstance(body, dict) or "system" not in body:
            return ProbeResult(False, latency_ms=ms, error=err or f"unexpected /system_stats response (HTTP {status})")
        system = body.get("system") or {}
        devices = body.get("devices") or []
        return ProbeResult(True, verified=True, latency_ms=ms,
                           version={"comfyui_version": system.get("comfyui_version"),
                                    "python_version": system.get("python_version")},
                           compatibility={"devices": [{"name": d.get("name"), "type": d.get("type"),
                                                       "vram_total": d.get("vram_total")} for d in devices][:4],
                                          "gpu": any(d.get("type") not in (None, "cpu") for d in devices)})

    def submit(self, workflow: dict[str, Any], client_id: str) -> str:
        status, body, err, _ = self.post("/prompt", {"prompt": workflow, "client_id": client_id})
        if status != 200 or not isinstance(body, dict) or "prompt_id" not in body:
            raise RuntimeError(err or f"ComfyUI refused the workflow (HTTP {status}): {str(body)[:300]}")
        return str(body["prompt_id"])

    def history(self, prompt_id: str) -> dict[str, Any] | None:
        status, body, err, _ = self.get(f"/history/{urllib.parse.quote(prompt_id)}")
        if status != 200 or not isinstance(body, dict):
            raise RuntimeError(err or f"HTTP {status}")
        return body.get(prompt_id)

    def view(self, filename: str, subfolder: str, folder_type: str) -> bytes:
        url = self.base + "/view?" + urllib.parse.urlencode({"filename": filename, "subfolder": subfolder,
                                                             "type": folder_type})
        status, body, err, _, headers = http.request("GET", url, timeout=self.timeout, max_bytes=50_000_000)
        if status != 200 or body is None:
            raise RuntimeError(err or f"HTTP {status}")
        return body

    def interrupt(self) -> None:
        self.post("/interrupt", {})


class SearXNGAdapter(Adapter):
    kind = "searxng"

    def probe(self) -> ProbeResult:
        started = time.monotonic()
        status, body, err, ms = self.get("/search", q="python programming language", format="json")
        if status != 200 or not isinstance(body, dict) or "results" not in body:
            return ProbeResult(False, latency_ms=ms or int((time.monotonic() - started) * 1000),
                               error=err or f"no SearXNG JSON results (HTTP {status}); is format=json enabled?")
        return ProbeResult(True, verified=len(body.get("results") or []) > 0, latency_ms=ms,
                           version={"searxng": True}, compatibility={"json_format": True,
                                                                     "results": len(body.get("results") or [])})


ADAPTERS: dict[str, type[Adapter]] = {a.kind: a for a in (OpenHandsAdapter, OpenClawAdapter, ComfyUIAdapter,
                                                         SearXNGAdapter)}
