"""Eternal Memory engine.

* Six memory kinds; importance, confidence, trust and source attribution.
* Duplicate detection via a normalised content hash (unique per agent).
* Retrieval uses PostgreSQL full-text search (no external embedding API);
  a vector adapter can be added later behind ``MemoryRetriever``.
* Model-generated content is stored with trust ``agent_claim`` and never
  silently promoted to ``verified``: only the owner can verify.
* Every query is scoped to one agent (memory isolation).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from typing import Any

from sqlalchemy import Float, cast, func, literal, or_, select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.errors import NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import MemoryKind, MemoryTrust
from nemesis.domain.models import AgentMemory

MAX_MEMORY_CHARS = 4_000


def normalise(content: str) -> str:
    return re.sub(r"\s+", " ", content.strip()).lower()


def content_hash(content: str) -> str:
    return hashlib.sha256(normalise(content).encode()).hexdigest()


def remember(
    session: Session,
    agent_id: uuid.UUID,
    *,
    kind: MemoryKind,
    content: str,
    source: str,
    importance: float = 0.5,
    confidence: float = 0.5,
    trust: MemoryTrust = MemoryTrust.AGENT_CLAIM,
    meta: dict[str, Any] | None = None,
    confidential: bool = False,
) -> tuple[AgentMemory, bool]:
    """Store a memory. Returns (memory, created). Duplicates reinforce the
    existing memory (importance/confidence take the max) instead of copying."""
    content = content.strip()[:MAX_MEMORY_CHARS]
    if not content:
        raise ValueError("Memory content must not be empty")
    h = content_hash(content)
    existing = session.scalar(select(AgentMemory).where(AgentMemory.agent_id == agent_id, AgentMemory.content_hash == h))
    if existing is not None:
        existing.importance = max(existing.importance, importance)
        existing.confidence = max(existing.confidence, confidence)
        existing.meta = {**existing.meta, "reinforced": int(existing.meta.get("reinforced", 0)) + 1}
        return existing, False
    memory = AgentMemory(
        agent_id=agent_id, kind=kind.value, content=content, source=source[:200],
        importance=min(max(importance, 0.0), 1.0), confidence=min(max(confidence, 0.0), 1.0),
        trust=trust.value, content_hash=h, meta=meta or {}, confidential=confidential,
    )
    session.add(memory)
    session.flush()
    return memory, True


def get_memory(session: Session, agent_id: uuid.UUID, memory_id: uuid.UUID) -> AgentMemory:
    memory = session.scalar(select(AgentMemory).where(AgentMemory.id == memory_id, AgentMemory.agent_id == agent_id))
    if memory is None:
        raise NotFoundError("Memory not found")
    return memory


def list_memories(
    session: Session, agent_id: uuid.UUID, *, kinds: list[str] | None = None, limit: int = 100, offset: int = 0
) -> list[AgentMemory]:
    stmt = select(AgentMemory).where(AgentMemory.agent_id == agent_id)
    if kinds:
        stmt = stmt.where(AgentMemory.kind.in_(kinds))
    return list(session.scalars(stmt.order_by(AgentMemory.created_at.desc()).limit(limit).offset(offset)))


def search(
    session: Session,
    agent_id: uuid.UUID,
    query: str,
    *,
    kinds: list[str] | None = None,
    limit: int = 8,
    min_importance: float = 0.0,
    touch: bool = True,
) -> list[AgentMemory]:
    """Relevance = full-text rank + importance + small recency bonus."""
    query = query.strip()[:500]
    stmt = select(AgentMemory).where(AgentMemory.agent_id == agent_id, AgentMemory.importance >= min_importance)
    if kinds:
        stmt = stmt.where(AgentMemory.kind.in_(kinds))
    dialect = session.get_bind().dialect.name
    if query and dialect == "postgresql":
        words = [w for w in re.findall(r"[A-Za-z0-9]{3,}", query.lower())][:20]
        if words:
            tsq = func.to_tsquery("english", " | ".join(words))
            doc = func.to_tsvector("english", AgentMemory.content)
            rank = func.ts_rank(doc, tsq)
            stmt = stmt.where(or_(doc.op("@@")(tsq), AgentMemory.importance >= 0.8))
            score = rank + AgentMemory.importance * literal(0.5)
        else:
            score = AgentMemory.importance
    elif query:
        like = [AgentMemory.content.ilike(f"%{w}%") for w in query.split()[:10]]
        stmt = stmt.where(or_(*like))
        score = AgentMemory.importance
    else:
        score = cast(AgentMemory.importance, Float)
    stmt = stmt.order_by(score.desc(), AgentMemory.created_at.desc()).limit(limit)
    results = list(session.scalars(stmt))
    if touch:
        now = utcnow()
        for m in results:
            m.access_count += 1
            m.last_accessed_at = now
    return results


def update_memory(
    session: Session, agent_id: uuid.UUID, memory_id: uuid.UUID, changes: dict[str, Any], *, actor_user_id: uuid.UUID
) -> AgentMemory:
    memory = get_memory(session, agent_id, memory_id)
    if "content" in changes:
        changes["content_hash"] = content_hash(changes["content"])
    for key, value in changes.items():
        setattr(memory, key, value.value if hasattr(value, "value") else value)
    audit(session, action="memory.update", actor_user_id=actor_user_id, target_type="agent_memory",
          target_id=memory.id, details={"agent_id": str(agent_id), "fields": sorted(changes)})
    return memory


def delete_memory(session: Session, agent_id: uuid.UUID, memory_id: uuid.UUID, *, actor_user_id: uuid.UUID) -> None:
    memory = get_memory(session, agent_id, memory_id)
    audit(session, action="memory.delete", actor_user_id=actor_user_id, target_type="agent_memory",
          target_id=memory.id, details={"agent_id": str(agent_id), "kind": memory.kind})
    session.delete(memory)


def serialize(m: AgentMemory) -> dict[str, Any]:
    return {
        "id": str(m.id), "kind": m.kind, "content": m.content, "source": m.source, "importance": m.importance,
        "confidence": m.confidence, "trust": m.trust, "confidential": m.confidential, "metadata": m.meta,
        "access_count": m.access_count, "created_at": m.created_at.isoformat() if m.created_at else None,
        "updated_at": m.updated_at.isoformat() if m.updated_at else None,
    }


def export_memories(session: Session, agent_id: uuid.UUID) -> list[dict[str, Any]]:
    return [serialize(m) for m in list_memories(session, agent_id, limit=100_000)]
