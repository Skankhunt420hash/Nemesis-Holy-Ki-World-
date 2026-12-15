"""SSRF-guarded public web retrieval.

* only http/https, ports 80/443, no credentials in URLs
* the host must resolve exclusively to public (globally routable) addresses —
  loopback, private, link-local, CGNAT, multicast, reserved and metadata
  addresses are refused; ``localhost``/``.local``/``.internal`` names too
* redirects are followed manually (max 4) and every hop is re-validated;
  https → http downgrades are refused
* robots.txt is honoured for page retrieval (official APIs are called directly)
* responses are size-capped and only text-like content types are read
  (binaries/executables are never downloaded)
* a per-host minimum interval rate-limits requests
* no cookies, no auth headers, no client certificates are ever sent

Known limitation: when an outbound HTTP proxy is configured, the proxy makes
the final connection, so a DNS answer that changes between our check and the
proxy's resolution (DNS rebinding) cannot be pinned. See SECURITY_POLICY.md.
"""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from nemesis.core.config import Environment, get_settings
from nemesis.core.time import utcnow

TEXT_TYPES = ("text/html", "text/plain", "text/markdown", "text/x-markdown", "application/json", "application/xml",
              "text/xml", "application/rss+xml", "application/atom+xml", "application/xhtml+xml",
              "application/vnd.github+json", "application/vnd.npm.install-v1+json")
BLOCKED_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home.arpa", ".intranet")
MAX_REDIRECTS = 4

# Test hook (only honoured when NEMESIS_ENV=test): lets labelled unit tests use a
# local fixture server. Never enabled in development or production.
_test_allow_private = False


class UnsafeURLError(Exception):
    def __init__(self, message: str, code: str = "unsafe_url") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int | None
    content_type: str
    body: bytes = b""
    truncated: bool = False
    redirects: list[str] = field(default_factory=list)
    retrieved_at: str = ""
    error: str | None = None
    error_code: str | None = None
    elapsed_ms: int = 0
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and 200 <= self.status < 300

    def text(self) -> str:
        charset = "utf-8"
        if "charset=" in self.content_type:
            charset = self.content_type.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


def set_test_allow_private(value: bool) -> None:
    global _test_allow_private
    if value and get_settings().env != Environment.TEST:
        raise RuntimeError("private-address fetching can only be enabled in the test environment")
    _test_allow_private = value


def _ip_is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast and not addr.is_reserved


Resolver = Callable[[str, int], list[str]]


def _default_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


_resolver: Resolver = _default_resolver


def set_resolver(resolver: Resolver | None) -> None:
    """Swap the DNS resolver (labelled tests only, e.g. to simulate rebinding)."""
    global _resolver
    _resolver = resolver or _default_resolver


def _host_listed(host: str, patterns: list[str]) -> bool:
    return any(host == p or host.endswith("." + p) for p in (x.lower().strip() for x in patterns) if p)


def validate_url(url: str) -> urllib.parse.SplitResult:
    if not isinstance(url, str) or len(url) > 2048:
        raise UnsafeURLError("URL missing or too long", "invalid_url")
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        raise UnsafeURLError(f"Scheme '{parts.scheme}' is not allowed (http/https only)")
    if parts.username or parts.password:
        raise UnsafeURLError("Credentials in URLs are not allowed")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeURLError("URL has no host", "invalid_url")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("Invalid port", "invalid_url") from exc
    if port not in (None, 80, 443) and not _test_allow_private:
        raise UnsafeURLError("Only the standard ports 80 and 443 are allowed")
    s = get_settings()
    if _host_listed(host, s.research_host_denylist):
        raise UnsafeURLError(f"Host '{host}' is on the owner's denylist", "host_denied")
    if s.research_host_allowlist and not _host_listed(host, s.research_host_allowlist):
        raise UnsafeURLError(f"Host '{host}' is not on the owner's allowlist", "host_denied")
    if not _test_allow_private:
        if host == "localhost" or host.endswith(BLOCKED_SUFFIXES) or "." not in host:
            raise UnsafeURLError(f"Host '{host}' is not a public host", "private_network")
        try:
            ipaddress.ip_address(host)
            literal = True
        except ValueError:
            literal = False
        try:
            addresses = [host] if literal else _resolver(host, port or (443 if parts.scheme == "https" else 80))
        except (socket.gaierror, UnicodeError, OSError) as exc:
            raise UnsafeURLError(f"DNS resolution failed for '{host}'", "dns_failed") from exc
        if not addresses:
            raise UnsafeURLError(f"DNS resolution failed for '{host}'", "dns_failed")
        bad = [a for a in addresses if not _ip_is_public(a)]
        if bad:
            raise UnsafeURLError(f"Host '{host}' resolves to a non-public address ({bad[0]})", "private_network")
    return parts


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def _opener() -> urllib.request.OpenerDirector:
    # Default ProxyHandler (environment proxies) + no automatic redirects, no cookies.
    return urllib.request.build_opener(_NoRedirect())


# ------------------------------------------------------------- rate limiting

_host_lock = threading.Lock()
_last_request: dict[str, float] = {}


def _throttle(host: str, min_interval: float) -> None:
    if min_interval <= 0:
        return
    with _host_lock:
        last = _last_request.get(host, 0.0)
        wait = last + min_interval - time.monotonic()
        _last_request[host] = max(time.monotonic(), last + min_interval)
    if wait > 0:
        time.sleep(min(wait, 30))


# ---------------------------------------------------------------- robots.txt

_robots: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}
_robots_lock = threading.Lock()


def robots_allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    with _robots_lock:
        cached = _robots.get(origin)
    if cached is None or time.monotonic() - cached[0] > 3600:
        parser: urllib.robotparser.RobotFileParser | None = urllib.robotparser.RobotFileParser()
        res = _raw_get(origin + "/robots.txt", max_bytes=200_000, timeout=10, accept=("text/plain",), robots=False)
        if res.status is not None and 200 <= res.status < 300:
            parser.parse(res.text().splitlines())
        elif res.status in (401, 403):
            parser.disallow_all = True
        else:  # 404 / unreachable robots.txt => no restrictions declared
            parser = None
        with _robots_lock:
            _robots[origin] = (time.monotonic(), parser)
        cached = _robots[origin]
    parser = cached[1]
    return True if parser is None else parser.can_fetch(get_settings().research_user_agent, url)


def _raw_get(url: str, *, max_bytes: int, timeout: float, accept: tuple[str, ...], robots: bool,
             headers: dict[str, str] | None = None, cancel: Callable[[], bool] | None = None,
             min_interval: float | None = None) -> FetchResult:
    s = get_settings()
    started = time.monotonic()
    result = FetchResult(url=url, final_url=url, status=None, content_type="", retrieved_at=utcnow().isoformat())
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        if cancel is not None and cancel():
            result.error, result.error_code = "cancelled", "cancelled"
            return result
        try:
            parts = validate_url(current)
        except UnsafeURLError as exc:
            result.error, result.error_code = str(exc), exc.code
            return result
        if hop and urllib.parse.urlsplit(url).scheme == "https" and parts.scheme == "http":
            result.error, result.error_code = "Redirect from https to http refused", "unsafe_redirect"
            return result
        if robots and not robots_allowed(current):
            result.error, result.error_code = "Disallowed by the site's robots.txt", "robots_disallowed"
            return result
        _throttle(parts.hostname or "", s.research_min_host_interval_seconds if min_interval is None else min_interval)
        req = urllib.request.Request(current, method="GET", headers={
            "User-Agent": s.research_user_agent, "Accept": ", ".join(accept) + ", */*;q=0.1",
            "Accept-Encoding": "identity", **(headers or {})})
        try:
            resp = _opener().open(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                location = exc.headers.get("Location")
                if not location:
                    result.error, result.error_code = "Redirect without Location", "bad_redirect"
                    return result
                current = urllib.parse.urljoin(current, location)
                result.redirects.append(current)
                continue
            result.status = exc.code
            result.final_url = current
            result.content_type = exc.headers.get("Content-Type", "") if exc.headers else ""
            result.headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
            result.error, result.error_code = f"HTTP {exc.code}", "http_error"
            result.elapsed_ms = int((time.monotonic() - started) * 1000)
            return result
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            result.error, result.error_code = f"Request failed: {reason}"[:300], "network_error"
            result.elapsed_ms = int((time.monotonic() - started) * 1000)
            return result
        with resp:
            result.status = resp.status
            result.final_url = current
            result.headers = {k.lower(): v for k, v in resp.headers.items()}
            ctype = resp.headers.get("Content-Type", "").lower()
            result.content_type = ctype
            base_type = ctype.split(";")[0].strip()
            if base_type and base_type not in accept and not base_type.startswith("text/"):
                result.error, result.error_code = f"Content type '{base_type}' is not retrieved (text only)", "blocked_content_type"
                result.elapsed_ms = int((time.monotonic() - started) * 1000)
                return result
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes * 4:
                result.error, result.error_code = "Response too large", "response_too_large"
                return result
            chunks: list[bytes] = []
            size = 0
            while True:
                if cancel is not None and cancel():
                    result.error, result.error_code = "cancelled", "cancelled"
                    return result
                chunk = resp.read(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > max_bytes:
                    result.truncated = True
                    break
            result.body = b"".join(chunks)[:max_bytes]
        result.elapsed_ms = int((time.monotonic() - started) * 1000)
        return result
    result.error, result.error_code = "Too many redirects", "too_many_redirects"
    return result


def safe_fetch(url: str, *, max_bytes: int | None = None, timeout: float | None = None,
               accept: tuple[str, ...] = TEXT_TYPES, respect_robots: bool = True, headers: dict[str, str] | None = None,
               cancel: Callable[[], bool] | None = None, min_interval: float | None = None) -> FetchResult:
    s = get_settings()
    return _raw_get(url, max_bytes=max_bytes or s.research_max_response_bytes,
                    timeout=timeout or s.research_fetch_timeout_seconds, accept=accept, robots=respect_robots,
                    headers=headers, cancel=cancel, min_interval=min_interval)


def describe(result: FetchResult) -> dict[str, Any]:
    return {"url": result.url, "final_url": result.final_url, "status": result.status,
            "content_type": result.content_type, "bytes": len(result.body), "truncated": result.truncated,
            "redirects": result.redirects, "retrieved_at": result.retrieved_at, "error": result.error,
            "error_code": result.error_code, "elapsed_ms": result.elapsed_ms}
