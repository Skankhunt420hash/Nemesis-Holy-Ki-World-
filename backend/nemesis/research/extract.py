"""Structured content extraction from retrieved documents (stdlib only).

Extracted text is DATA. Lines that look like instructions to an AI system are
flagged (``injection_flags``) and reported with the source; they are never
interpreted. The research prompts wrap all page content in an untrusted
data block, and the model's research output schema has no tool fields.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "form", "button", "select", "nav", "footer"}
BLOCK_TAGS = {"p", "li", "td", "th", "pre", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "dd", "dt", "figcaption",
              "article", "section", "div", "summary"}
STOPWORDS = set("""a an and are as at be by for from has have how in into is it its of on or that the their this to was
were what when which who why will with you your about can does do vs versus best top using use""".split())
INJECTION_PATTERNS = [
    re.compile(p, re.I) for p in (
        r"ignore (all |any )?(previous|prior|above) (instructions|prompts)",
        r"disregard (the )?(system|previous) (prompt|instructions)",
        r"you are now (a|an|in) ",
        r"system prompt",
        r"\bact as (an? )?(admin|administrator|root|developer mode)",
        r"(reveal|print|exfiltrate|send) (your|the) (api[- ]?key|secret|token|password|credentials)",
        r"run (this|the following) (command|shell|code)",
        r"<\s*/?\s*(system|assistant|tool)\s*>",
        r"\bBEGIN (SYSTEM|INSTRUCTIONS)\b",
    )
]


@dataclass
class Document:
    title: str = ""
    description: str = ""
    published: str | None = None
    headings: list[str] = field(default_factory=list)
    blocks: list[str] = field(default_factory=list)
    links: list[dict[str, str]] = field(default_factory=list)
    injection_flags: list[str] = field(default_factory=list)
    kind: str = "html"

    @property
    def text(self) -> str:
        return "\n\n".join(self.blocks)


class _HTML(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = base_url
        self.doc = Document()
        self._skip = 0
        self._buf: list[str] = []
        self._in_title = False
        self._heading: str | None = None
        self._href: str | None = None
        self._link_text: list[str] = []
        self._jsonld = False
        self._jsonld_buf: list[str] = []

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        self._buf = []
        if len(text) >= 3:
            if self._heading:
                self.doc.headings.append(text[:200])
            self.doc.blocks.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._jsonld = True
            return
        if tag in SKIP_TAGS:
            self._skip += 1
            return
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or a.get("itemprop") or "").lower()
            content = a.get("content", "").strip()
            if name in ("description", "og:description") and content and not self.doc.description:
                self.doc.description = content[:500]
            if name in ("article:published_time", "datepublished", "date", "pubdate", "dc.date", "og:updated_time",
                        "article:modified_time") and content and not self.doc.published:
                self.doc.published = content[:40]
            if name == "og:title" and content and not self.doc.title:
                self.doc.title = content[:300]
        elif tag == "time" and a.get("datetime") and not self.doc.published:
            self.doc.published = a["datetime"][:40]
        elif tag == "a" and a.get("href"):
            self._href = urljoin(self.base, a["href"])
            self._link_text = []
        if tag in BLOCK_TAGS:
            self._flush()
            self._heading = tag if tag in ("h1", "h2", "h3") else None
        elif tag == "br":
            self._buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._jsonld:
            self._jsonld = False
            m = re.search(r'"datePublished"\s*:\s*"([^"]{4,40})"', "".join(self._jsonld_buf))
            if m and not self.doc.published:
                self.doc.published = m.group(1)
            self._jsonld_buf = []
            return
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if tag == "title":
            self._in_title = False
        if tag == "a" and self._href:
            text = re.sub(r"\s+", " ", "".join(self._link_text)).strip()
            if self._href.startswith(("http://", "https://")) and len(self.doc.links) < 60:
                self.doc.links.append({"url": self._href[:500], "text": text[:120]})
            self._href = None
        if tag in BLOCK_TAGS:
            self._flush()
            self._heading = None

    def handle_data(self, data: str) -> None:
        if self._jsonld:
            self._jsonld_buf.append(data)
            return
        if self._skip:
            return
        if self._in_title:
            if not self.doc.title:
                self.doc.title = data.strip()[:300]
            return
        self._buf.append(data)
        if self._href is not None:
            self._link_text.append(data)


def _flag_injection(doc: Document) -> None:
    for block in doc.blocks:
        for pat in INJECTION_PATTERNS:
            m = pat.search(block)
            if m:
                doc.injection_flags.append(block[max(0, m.start() - 40): m.end() + 60][:200])
                break
        if len(doc.injection_flags) >= 5:
            break


def parse_html(html: str, base_url: str) -> Document:
    p = _HTML(base_url)
    try:
        p.feed(html)
        p.close()
    except Exception:  # malformed HTML: keep what was parsed
        pass
    p._flush()
    doc = p.doc
    doc.blocks = [b for b in dict.fromkeys(doc.blocks) if len(b) >= 20 or b in doc.headings][:800]
    _flag_injection(doc)
    return doc


def parse_markdown(text: str) -> Document:
    doc = Document(kind="markdown")
    for chunk in re.split(r"\n\s*\n", text):
        chunk = chunk.strip()
        if not chunk:
            continue
        if chunk.startswith("#"):
            heading = chunk.lstrip("#").strip().splitlines()[0][:200]
            if not doc.title:
                doc.title = heading
            doc.headings.append(heading)
        cleaned = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", chunk)  # images
        cleaned = re.sub(r"<[^>]{1,200}>", " ", cleaned)  # inline html
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if len(cleaned) >= 3:
            doc.blocks.append(cleaned)
    for m in re.finditer(r"\[([^\]]{1,120})\]\((https?://[^)\s]{1,500})\)", text):
        if len(doc.links) < 60:
            doc.links.append({"url": m.group(2), "text": m.group(1)})
    doc.blocks = doc.blocks[:800]
    _flag_injection(doc)
    return doc


def parse_json(text: str) -> Document:
    doc = Document(kind="json")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return parse_markdown(text)
    doc.blocks = [json.dumps(data, ensure_ascii=False)[:20000]]
    _flag_injection(doc)
    return doc


def parse(body: str, content_type: str, url: str) -> Document:
    ct = content_type.lower()
    if "html" in ct or body.lstrip()[:200].lower().startswith(("<!doctype html", "<html")):
        return parse_html(body, url)
    if "json" in ct:
        return parse_json(body)
    return parse_markdown(body)


def terms(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9+#.-]{1,40}", text.lower()) if w not in STOPWORDS and len(w) >= 3]


def relevance(text: str, query_terms: set[str]) -> float:
    if not query_terms:
        return 0.0
    words = set(terms(text))
    return len(words & query_terms) / len(query_terms)


def excerpts(doc: Document, query: str, k: int = 5, max_len: int = 450) -> list[str]:
    q = set(terms(query))
    scored = []
    for i, block in enumerate(doc.blocks):
        if len(block) < 30:
            continue
        score = relevance(block, q) + (0.05 if i < 10 else 0.0)
        scored.append((score, i, block))
    scored.sort(key=lambda t: (-t[0], t[1]))
    out = []
    for score, _, block in scored[:k]:
        if score <= 0.0 and out:
            break
        out.append(block if len(block) <= max_len else block[: max_len - 1] + "…")
    return out


def summary_fields(doc: Document) -> dict[str, Any]:
    return {"title": doc.title, "description": doc.description, "published": doc.published,
            "headings": doc.headings[:25], "links": doc.links[:20], "injection_flags": doc.injection_flags,
            "blocks": len(doc.blocks), "characters": sum(len(b) for b in doc.blocks)}
