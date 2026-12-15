"""Search-provider adapters. Every result carries real source metadata.

Built-in adapters use official public APIs that need no key:

* ``github`` — GitHub REST repository search (api.github.com/search/repositories)
* ``npm``    — npm registry search (registry.npmjs.org/-/v1/search)
* ``pypi``   — PyPI JSON API *exact-name lookups* (PyPI offers no search API;
  this adapter only checks candidate package names derived from the query)
* ``searxng`` — an owner-configured SearXNG instance (``format=json``)

If a provider is unreachable or rate-limited, the error is reported with the
provider status. Results are never invented.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from nemesis.core.config import get_settings
from nemesis.core.time import utcnow
from nemesis.research import netguard


@dataclass
class SearchResult:
    url: str
    title: str
    snippet: str
    provider: str
    rank: int
    published: str | None = None
    updated: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)
    retrieved_at: str = field(default_factory=lambda: utcnow().isoformat())

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProviderOutcome:
    provider: str
    query: str
    status: str  # ok | error | rate_limited | unavailable
    results: list[SearchResult] = field(default_factory=list)
    error: str | None = None
    request_url: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"provider": self.provider, "query": self.query, "status": self.status, "error": self.error,
                "request_url": self.request_url, "results": [r.as_dict() for r in self.results]}


def _json(res: netguard.FetchResult) -> Any:
    return json.loads(res.text())


def _fail(provider: str, query: str, res: netguard.FetchResult, url: str) -> ProviderOutcome:
    status = "rate_limited" if res.status in (403, 429) and ("rate" in res.text().lower() or res.status == 429) else "error"
    return ProviderOutcome(provider, query, status, error=res.error or f"HTTP {res.status}", request_url=url)


def github_search(query: str, limit: int, cancel: Callable[[], bool] | None = None) -> ProviderOutcome:
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({"q": query, "per_page": min(limit, 20)})
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token_env = os.environ.get("NEMESIS_RESEARCH_GITHUB_TOKEN_ENV")  # optional: names an env var holding a token
    if token_env and token_env.startswith("NEMESIS_PROVIDER_") and os.environ.get(token_env):
        headers["Authorization"] = f"Bearer {os.environ[token_env]}"
    # Official API (robots.txt governs crawlers, not API clients); unauthenticated search allows ~10 req/min.
    res = netguard.safe_fetch(url, respect_robots=False, headers=headers, cancel=cancel, min_interval=6.5,
                              accept=("application/json", "application/vnd.github+json"))
    if not res.ok:
        return _fail("github", query, res, url)
    items = _json(res).get("items", [])[:limit]
    out = []
    for i, it in enumerate(items):
        lic = (it.get("license") or {}).get("spdx_id")
        out.append(SearchResult(
            url=it["html_url"], title=it.get("full_name", ""), snippet=(it.get("description") or "")[:400],
            provider="github", rank=i + 1, published=it.get("created_at"), updated=it.get("pushed_at"),
            meta={"stars": it.get("stargazers_count"), "license": lic, "language": it.get("language"),
                  "topics": (it.get("topics") or [])[:10], "homepage": it.get("homepage"),
                  "archived": it.get("archived"), "full_name": it.get("full_name"),
                  "default_branch": it.get("default_branch")}))
    return ProviderOutcome("github", query, "ok", out, request_url=url)


def npm_search(query: str, limit: int, cancel: Callable[[], bool] | None = None) -> ProviderOutcome:
    url = "https://registry.npmjs.org/-/v1/search?" + urllib.parse.urlencode({"text": query, "size": min(limit, 20)})
    res = netguard.safe_fetch(url, respect_robots=False, cancel=cancel, accept=("application/json",))
    if not res.ok:
        return _fail("npm", query, res, url)
    out = []
    for i, obj in enumerate(_json(res).get("objects", [])[:limit]):
        pkg = obj.get("package", {})
        links = pkg.get("links") or {}
        out.append(SearchResult(
            url=links.get("npm") or f"https://www.npmjs.com/package/{pkg.get('name')}", title=pkg.get("name", ""),
            snippet=(pkg.get("description") or "")[:400], provider="npm", rank=i + 1, published=pkg.get("date"),
            meta={"version": pkg.get("version"), "repository": links.get("repository"), "homepage": links.get("homepage"),
                  "license": pkg.get("license"), "keywords": (pkg.get("keywords") or [])[:10], "name": pkg.get("name")}))
    return ProviderOutcome("npm", query, "ok", out, request_url=url)


_PYPI_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,60}$")


def pypi_candidates(query: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9._-]*", query.lower()) if len(w) > 2]
    names: list[str] = []
    for w in words:
        names.append(w)
    for a, b in zip(words, words[1:], strict=False):
        names += [f"{a}-{b}", f"{a}{b}"]
    return [n for n in dict.fromkeys(names) if _PYPI_NAME.match(n)][:8]


def pypi_lookup(query: str, limit: int, cancel: Callable[[], bool] | None = None) -> ProviderOutcome:
    out: list[SearchResult] = []
    tried = []
    for name in pypi_candidates(query):
        if len(out) >= limit or (cancel and cancel()):
            break
        url = f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json"
        tried.append(name)
        res = netguard.safe_fetch(url, respect_robots=False, cancel=cancel, accept=("application/json",),
                                  max_bytes=3_000_000)
        if res.status == 404:
            continue
        if not res.ok:
            return _fail("pypi", query, res, url)
        info = _json(res).get("info", {})
        urls = info.get("project_urls") or {}
        out.append(SearchResult(
            url=info.get("package_url") or f"https://pypi.org/project/{name}/", title=info.get("name", name),
            snippet=(info.get("summary") or "")[:400], provider="pypi", rank=len(out) + 1,
            meta={"version": info.get("version"), "license": info.get("license_expression") or (info.get("license") or "")[:80],
                  "requires_python": info.get("requires_python"), "home_page": info.get("home_page"),
                  "project_urls": dict(list(urls.items())[:8]), "name": info.get("name")}))
    return ProviderOutcome("pypi", query, "ok", out, request_url=f"https://pypi.org/pypi/<name>/json for {tried}")


def searxng_base_url() -> str | None:
    """Owner-configured SearXNG endpoint: settings or an enabled SearXNG integration."""
    if get_settings().searxng_url:
        return get_settings().searxng_url
    from nemesis.core.database import session_scope
    from nemesis.domain.models import Integration

    with session_scope() as s:
        row = s.query(Integration).filter(Integration.kind == "searxng", Integration.enabled.is_(True)).first()
        return row.base_url if row else None


def searxng_search(query: str, limit: int, cancel: Callable[[], bool] | None = None) -> ProviderOutcome:
    base = searxng_base_url()
    if not base:
        return ProviderOutcome("searxng", query, "unavailable", error="No SearXNG instance configured")
    url = base.rstrip("/") + "/search?" + urllib.parse.urlencode({"q": query, "format": "json"})
    # The owner configured this endpoint (it may be local), so it bypasses the public-host guard;
    # the result URLs it returns are still fetched through the guard.
    from nemesis.integrations.http import owner_endpoint_get

    status, body, err = owner_endpoint_get(url, timeout=get_settings().research_fetch_timeout_seconds)
    if status != 200 or body is None:
        return ProviderOutcome("searxng", query, "error", error=err or f"HTTP {status}", request_url=url)
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return ProviderOutcome("searxng", query, "error", error="SearXNG did not return JSON (enable format=json)",
                               request_url=url)
    out = []
    for i, r in enumerate(data.get("results", [])[:limit]):
        if not str(r.get("url", "")).startswith(("http://", "https://")):
            continue
        out.append(SearchResult(url=r["url"], title=(r.get("title") or "")[:300], snippet=(r.get("content") or "")[:400],
                                provider="searxng", rank=i + 1, published=r.get("publishedDate"),
                                meta={"engine": r.get("engine"), "engines": r.get("engines", [])[:5]}))
    return ProviderOutcome("searxng", query, "ok", out, request_url=url)


PROVIDERS: dict[str, Callable[[str, int, Callable[[], bool] | None], ProviderOutcome]] = {
    "github": github_search, "npm": npm_search, "pypi": pypi_lookup, "searxng": searxng_search,
}


def enabled_providers() -> list[str]:
    names = [p for p in get_settings().research_providers if p in PROVIDERS]
    if "searxng" not in names and searxng_base_url():
        names.append("searxng")
    return names


def search(query: str, *, providers: list[str] | None = None, limit: int = 6,
           cancel: Callable[[], bool] | None = None) -> list[ProviderOutcome]:
    chosen = [p for p in (providers or enabled_providers()) if p in enabled_providers()]
    outcomes = []
    for name in chosen:
        if cancel and cancel():
            break
        try:
            outcomes.append(PROVIDERS[name](query, limit, cancel))
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            outcomes.append(ProviderOutcome(name, query, "error", error=f"Malformed provider response: {exc}"[:200]))
    return outcomes


def readable_url(result: dict[str, Any]) -> tuple[str, str]:
    """(url to retrieve, how) — the official documentation endpoint for a search result."""
    meta = result.get("meta") or {}
    if result.get("provider") == "github" and meta.get("full_name"):
        branch = meta.get("default_branch") or "HEAD"
        return f"https://raw.githubusercontent.com/{meta['full_name']}/{branch}/README.md", "github README (raw)"
    if result.get("provider") == "npm" and meta.get("name"):
        repo = str(meta.get("repository") or "")
        m = re.match(r"https://github\.com/([^/]+/[^/#?]+?)(?:\.git)?(?:[/#?].*)?$", repo)
        if m:
            return f"https://raw.githubusercontent.com/{m.group(1)}/HEAD/README.md", "npm package repository README (raw)"
        return f"https://registry.npmjs.org/{urllib.parse.quote(meta['name'], safe='@')}/latest", "npm registry metadata"
    if result.get("provider") == "pypi" and meta.get("name"):
        return f"https://pypi.org/pypi/{urllib.parse.quote(meta['name'])}/json", "PyPI JSON (description)"
    return result["url"], "web page"
