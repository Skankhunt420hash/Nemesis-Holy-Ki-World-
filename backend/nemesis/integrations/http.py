"""HTTP helper for OWNER-CONFIGURED endpoints (integrations, SearXNG, providers).

These URLs come from an administrator, not from a model, so they may point
at local services (e.g. a ComfyUI on 127.0.0.1). They are still restricted to
http/https, never follow redirects, cap response sizes, and only send an API
key read from a ``NEMESIS_PROVIDER_*`` / ``NEMESIS_INTEGRATION_*`` environment
variable named by the owner (keys are never stored in the database).
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API_KEY_ENV_PATTERN = re.compile(r"^NEMESIS_(PROVIDER|INTEGRATION)_[A-Z0-9_]{1,80}$")
MAX_BYTES = 20_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def validate_base_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("base_url must be an http(s) URL")
    if parts.username or parts.password:
        raise ValueError("credentials must not be embedded in the URL; use api_key_env")
    return url.strip().rstrip("/")


def api_key(env_name: str | None) -> str | None:
    if not env_name:
        return None
    if not API_KEY_ENV_PATTERN.match(env_name):
        raise ValueError("api_key_env must look like NEMESIS_INTEGRATION_<NAME> or NEMESIS_PROVIDER_<NAME>")
    return os.environ.get(env_name) or None


def request(method: str, url: str, *, body: Any = None, headers: dict[str, str] | None = None, timeout: float = 30.0,
            raw_body: bytes | None = None, max_bytes: int = MAX_BYTES) -> tuple[int | None, bytes | None, str | None, int, dict[str, str]]:
    """Returns (status, body, error, latency_ms, response headers)."""
    data = raw_body if raw_body is not None else (json.dumps(body).encode() if body is not None else None)
    hdrs = {"Accept": "application/json", "User-Agent": "NEMESIS-Integration/0.3", **(headers or {})}
    if data is not None and raw_body is None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    started = time.monotonic()
    try:
        with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
            payload = resp.read(max_bytes + 1)
            if len(payload) > max_bytes:
                return resp.status, None, "response too large", int((time.monotonic() - started) * 1000), {}
            return resp.status, payload, None, int((time.monotonic() - started) * 1000), {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode("utf-8", errors="replace") if exc.fp else ""
        return exc.code, None, f"HTTP {exc.code}: {detail[:300]}", int((time.monotonic() - started) * 1000), \
            {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, None, f"connection failed: {getattr(exc, 'reason', exc)}"[:300], int((time.monotonic() - started) * 1000), {}


def owner_endpoint_get(url: str, *, timeout: float = 30.0, headers: dict[str, str] | None = None) -> tuple[int | None, bytes | None, str | None]:
    status, body, err, _, _ = request("GET", url, timeout=timeout, headers=headers)
    return status, body, err


def get_json(url: str, *, timeout: float = 30.0, headers: dict[str, str] | None = None) -> tuple[int | None, Any, str | None, int]:
    status, body, err, ms, _ = request("GET", url, timeout=timeout, headers=headers)
    if body is None:
        return status, None, err, ms
    try:
        return status, json.loads(body), None, ms
    except json.JSONDecodeError:
        return status, None, "response is not JSON", ms


def post_json(url: str, payload: Any, *, timeout: float = 30.0, headers: dict[str, str] | None = None) -> tuple[int | None, Any, str | None, int]:
    status, body, err, ms, _ = request("POST", url, body=payload, timeout=timeout, headers=headers)
    if body is None:
        return status, None, err, ms
    try:
        return status, json.loads(body) if body.strip() else {}, None, ms
    except json.JSONDecodeError:
        return status, None, "response is not JSON", ms
