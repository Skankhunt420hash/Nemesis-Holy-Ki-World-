"""Intelligent Model Router.

Candidate order for (agent, task kind):
 1. agent-specific assignments for this task kind (priority ascending)
 2. the owner's manual selection on the agent (provider + model)
 3. global assignments for this task kind
 4. global assignments for ``general``

Filters: provider enabled; cost class — ``paid`` AND ``unknown`` are blocked
unless paid services are enabled (unknown pricing is never treated as free);
currently rate-limited providers are skipped; providers whose structured
output FAILED its benchmark are skipped for structured tasks; the required
context size must fit. Fallback to the next candidate happens only on
transport-level failures (unavailable, timeout, rate limit, server error) and
only when the assignment allows fallback. Paid fallback stays impossible
while paid services are disabled.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.brain import service as brain_service
from nemesis.brain.errors import (
    NoProviderError,
    ProviderRateLimitedError,
    ProviderServerError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from nemesis.core.errors import AppError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import ModelTaskKind
from nemesis.domain.models import Agent, AIProvider, ModelAssignment
from nemesis.events.service import record_event

T = TypeVar("T", bound=BaseModel)
FALLBACK_ERRORS = (ProviderUnavailableError, ProviderTimeoutError, ProviderRateLimitedError, ProviderServerError)


@dataclass
class Candidate:
    provider: AIProvider
    model: str
    source: str  # agent_assignment | manual | global_assignment | global_general
    allow_fallback: bool = True
    assignment_id: uuid.UUID | None = None

    def describe(self) -> dict[str, Any]:
        return {"provider_id": str(self.provider.id), "provider": self.provider.name, "model": self.model,
                "source": self.source, "cost_class": self.provider.cost_class, "allow_fallback": self.allow_fallback,
                "assignment_id": str(self.assignment_id) if self.assignment_id else None}


def cost_blocked(provider: AIProvider) -> str | None:
    return brain_service.cost_block_reason(provider)


def exclusion_reason(provider: AIProvider | None, kind: ModelTaskKind, *, min_context: int = 0) -> str | None:
    if provider is None:
        return "provider missing"
    if not provider.enabled:
        return "provider disabled"
    blocked = cost_blocked(provider)
    if blocked:
        return blocked
    if provider.rate_limited_until and provider.rate_limited_until > utcnow():
        return f"rate limited until {provider.rate_limited_until.isoformat()}"
    if kind is not ModelTaskKind.GENERAL and (provider.capability_metadata or {}).get("structured_output") == "failed":
        return "structured output failed its benchmark"
    if min_context and provider.context_limit_tokens < min_context:
        return f"context {provider.context_limit_tokens} < required {min_context}"
    return None


def candidates(session: Session, agent: Agent, kind: ModelTaskKind, *, min_context: int = 0,
               explain: list[dict[str, Any]] | None = None) -> list[Candidate]:
    rows = list(session.scalars(select(ModelAssignment).where(
        ModelAssignment.enabled.is_(True),
        ModelAssignment.task_kind.in_([kind.value, ModelTaskKind.GENERAL.value]),
        (ModelAssignment.agent_id == agent.id) | ModelAssignment.agent_id.is_(None))
        .order_by(ModelAssignment.priority, ModelAssignment.created_at)))
    ordered: list[Candidate] = []
    for r in rows:
        if r.agent_id == agent.id and r.task_kind == kind.value:
            ordered.append(Candidate(session.get(AIProvider, r.provider_id), r.model, "agent_assignment", r.allow_fallback, r.id))
    if agent.provider_id:
        provider = session.get(AIProvider, agent.provider_id)
        model = agent.model_name or (provider.default_model if provider else None)
        if provider is not None and model:
            ordered.append(Candidate(provider, model, "manual"))
    for r in rows:
        if r.agent_id is None and r.task_kind == kind.value and kind is not ModelTaskKind.GENERAL:
            ordered.append(Candidate(session.get(AIProvider, r.provider_id), r.model, "global_assignment", r.allow_fallback, r.id))
    for r in rows:
        if r.agent_id is None and r.task_kind == ModelTaskKind.GENERAL.value:
            ordered.append(Candidate(session.get(AIProvider, r.provider_id), r.model, "global_general", r.allow_fallback, r.id))
    out: list[Candidate] = []
    seen: set[tuple[uuid.UUID, str]] = set()
    for c in ordered:
        if c.provider is None or (c.provider.id, c.model) in seen:
            continue
        seen.add((c.provider.id, c.model))
        reason = exclusion_reason(c.provider, kind, min_context=min_context)
        if explain is not None:
            explain.append({**c.describe(), "excluded": reason})
        if reason is None:
            out.append(c)
    return out


def resolve(session: Session, agent: Agent, kind: ModelTaskKind) -> brain_service.Brain:
    """First usable candidate as a Brain (no fallback). Raises NoProviderError."""
    if not agent.is_intelligent:
        raise NoProviderError("This is an ordinary simulated creature; it has no AI runtime")
    cands = candidates(session, agent, kind)
    if not cands:
        if agent.provider_id is None and not session.scalar(select(ModelAssignment.id).limit(1)):
            raise NoProviderError("No AI provider is assigned: this agent cannot currently perform AI reasoning")
        return brain_service.resolve_brain(session, agent)  # raises the precise reason (disabled, paid, ...)
    c = cands[0]
    return brain_service.Brain(provider=c.provider, model=c.model, adapter=brain_service.adapter_for(c.provider))


def _routed(session: Session, agent: Agent, kind: ModelTaskKind, call: Callable[[brain_service.Brain], T]) -> T:
    if not agent.is_intelligent:
        raise NoProviderError("This is an ordinary simulated creature; it has no AI runtime")
    cands = candidates(session, agent, kind)
    if not cands:
        return call(resolve(session, agent, kind))
    last: Exception | None = None
    for i, c in enumerate(cands):
        brain = brain_service.Brain(provider=c.provider, model=c.model, adapter=brain_service.adapter_for(c.provider))
        try:
            return call(brain)
        except FALLBACK_ERRORS as exc:
            last = exc
            if isinstance(exc, ProviderRateLimitedError):
                c.provider.rate_limited_until = utcnow() + timedelta(seconds=60)
            if not c.allow_fallback or i == len(cands) - 1:
                raise
            record_event(session, "brain.fallback", agent_id=agent.id,
                         payload={"task_kind": kind.value, "from": c.describe(), "to": cands[i + 1].describe(),
                                  "error": f"{type(exc).__name__}: {exc}"[:300]})
    assert last is not None
    raise last


def generate_structured_routed(session: Session, agent: Agent, kind: ModelTaskKind, schema: type[T], messages: list[Any],
                               **kwargs: Any) -> T:
    return _routed(session, agent, kind, lambda brain: brain_service.generate_structured(
        session, brain, schema, messages, agent_id=agent.id, **kwargs))


def generate_text_routed(session: Session, agent: Agent, kind: ModelTaskKind, messages: list[Any], **kwargs: Any
                         ) -> tuple[str, str]:
    """Returns (text, "provider/model") so callers can record provenance."""
    used: dict[str, str] = {}

    def call(brain: brain_service.Brain) -> str:
        used["by"] = f"{brain.provider.name}/{brain.model}"
        return brain_service.generate_text(session, brain, messages, agent_id=agent.id, **kwargs)

    text = _routed(session, agent, kind, call)
    return text, used.get("by", "")


def serialize(a: ModelAssignment) -> dict[str, Any]:
    return {"id": str(a.id), "task_kind": a.task_kind, "agent_id": str(a.agent_id) if a.agent_id else None,
            "provider_id": str(a.provider_id), "model": a.model, "priority": a.priority, "enabled": a.enabled,
            "allow_fallback": a.allow_fallback}


def create_assignment(session: Session, data: dict[str, Any], *, actor_user_id: uuid.UUID) -> ModelAssignment:
    provider = session.get(AIProvider, data["provider_id"])
    if provider is None:
        raise NotFoundError("Provider not found")
    kind = ModelTaskKind(data["task_kind"])
    if data.get("agent_id") and session.get(Agent, data["agent_id"]) is None:
        raise NotFoundError("Agent not found")
    if session.scalar(select(ModelAssignment.id).where(
            ModelAssignment.task_kind == kind.value, ModelAssignment.provider_id == provider.id,
            ModelAssignment.model == data["model"],
            (ModelAssignment.agent_id == data.get("agent_id")) if data.get("agent_id") else ModelAssignment.agent_id.is_(None))):
        raise AppError("This route already exists", code="duplicate_assignment")
    a = ModelAssignment(task_kind=kind.value, agent_id=data.get("agent_id"), provider_id=provider.id, model=data["model"],
                        priority=data.get("priority", 0), enabled=data.get("enabled", True),
                        allow_fallback=data.get("allow_fallback", True))
    session.add(a)
    session.flush()
    audit(session, action="model_assignment.create", actor_user_id=actor_user_id, target_type="model_assignment",
          target_id=a.id, details=serialize(a))
    record_event(session, "brain.route_changed", actor_user_id=actor_user_id, payload=serialize(a))
    return a


def delete_assignment(session: Session, assignment_id: uuid.UUID, *, actor_user_id: uuid.UUID) -> None:
    a = session.get(ModelAssignment, assignment_id)
    if a is None:
        raise NotFoundError("Assignment not found")
    session.delete(a)
    audit(session, action="model_assignment.delete", actor_user_id=actor_user_id, target_type="model_assignment",
          target_id=assignment_id)


def explain_routes(session: Session, agent: Agent) -> dict[str, Any]:
    out = {}
    for kind in ModelTaskKind:
        trace: list[dict[str, Any]] = []
        usable = candidates(session, agent, kind, explain=trace)
        out[kind.value] = {"selected": usable[0].describe() if usable else None, "candidates": trace}
    return out
