"""Provider management and model invocation."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.brain.adapters import Adapter, ChatRequest, ChatResponse, Message, build_adapter
from nemesis.brain.errors import (
    CancelledError,
    NoProviderError,
    PaidProviderBlockedError,
    ProviderError,
    StructuredOutputError,
)
from nemesis.brain.structured import extract_json, inline_schema, strip_private_reasoning
from nemesis.core.config import Environment, get_settings
from nemesis.core.errors import AppError, ConflictError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import CostClass, ProviderKind, ProviderStatus
from nemesis.domain.models import AIProvider, Agent
from nemesis.resources import budget

logger = logging.getLogger("nemesis.brain")
T = TypeVar("T", bound=BaseModel)
CancelCheck = Callable[[], bool]


def _assert_kind_allowed(kind: str) -> None:
    s = get_settings()
    if kind == ProviderKind.MOCK_TEST.value and not (s.allow_mock_provider and s.env == Environment.TEST):
        raise AppError("Mock providers are only allowed in the automated test environment", code="mock_not_allowed")


def adapter_for(provider: AIProvider) -> Adapter:
    _assert_kind_allowed(provider.kind)
    return build_adapter(
        provider.kind,
        provider.base_url,
        api_key_env=provider.api_key_env,
        timeout=provider.timeout_seconds,
        structured_output=provider.structured_output,
    )


# --------------------------------------------------------------------------- CRUD


LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def default_cost_class(kind: str, base_url: str, is_paid: bool) -> str:
    """Owner can override. Unknown pricing is never assumed to be free."""
    import urllib.parse

    if is_paid:
        return CostClass.PAID.value
    if kind == ProviderKind.MOCK_TEST.value:
        return CostClass.LOCAL.value
    host = (urllib.parse.urlsplit(base_url).hostname or "").lower()
    return CostClass.LOCAL.value if host in LOCAL_HOSTS else CostClass.UNKNOWN.value


def cost_block_reason(provider: AIProvider) -> str | None:
    if get_settings().paid_services_enabled:
        return None
    if provider.is_paid or provider.cost_class == CostClass.PAID.value:
        return "Paid providers are disabled by configuration"
    if provider.cost_class == CostClass.UNKNOWN.value:
        return ("Provider pricing is unknown and unknown pricing is never treated as free: classify it as "
                "'local' or 'free_tier' (owner decision) or enable paid services")
    return None


def _normalise_cost(data: dict, current: AIProvider | None = None) -> None:
    is_paid = data.get("is_paid", current.is_paid if current else False)
    cost = data.get("cost_class")
    if cost is None and current is None:
        data["cost_class"] = default_cost_class(data["kind"], data["base_url"], bool(is_paid))
    elif cost == CostClass.PAID.value:
        data["is_paid"] = True
    elif cost is not None and is_paid and "is_paid" not in data:
        data["is_paid"] = False
    elif cost is not None and data.get("is_paid"):
        raise AppError("is_paid=true requires cost_class 'paid'", code="invalid_cost_class")
    if data.get("is_paid") and data.get("cost_class") is None and current is not None:
        data["cost_class"] = CostClass.PAID.value


def create_provider(session: Session, data: dict, *, actor_user_id: uuid.UUID) -> AIProvider:
    _assert_kind_allowed(data["kind"])
    _normalise_cost(data)
    if session.scalar(select(AIProvider.id).where(AIProvider.name == data["name"])):
        raise ConflictError("A provider with this name already exists")
    provider = AIProvider(**data)
    session.add(provider)
    session.flush()
    audit(session, action="provider.create", actor_user_id=actor_user_id, target_type="ai_provider",
          target_id=provider.id, details={"kind": provider.kind, "base_url": provider.base_url, "is_paid": provider.is_paid,
                   "cost_class": provider.cost_class})
    return provider


def update_provider(session: Session, provider_id: uuid.UUID, changes: dict, *, actor_user_id: uuid.UUID) -> AIProvider:
    provider = get_provider(session, provider_id)
    _normalise_cost(changes, provider)
    for key, value in changes.items():
        setattr(provider, key, value)
    audit(session, action="provider.update", actor_user_id=actor_user_id, target_type="ai_provider",
          target_id=provider.id, details={"fields": sorted(changes)})
    return provider


def get_provider(session: Session, provider_id: uuid.UUID) -> AIProvider:
    provider = session.get(AIProvider, provider_id)
    if provider is None:
        raise NotFoundError("Provider not found")
    return provider


def list_providers(session: Session) -> list[AIProvider]:
    return list(session.scalars(select(AIProvider).order_by(AIProvider.created_at)))


def _record_status(provider: AIProvider, ok: bool, error: str | None = None, latency_ms: int | None = None) -> None:
    provider.last_checked_at = utcnow()
    if ok:
        provider.status = ProviderStatus.AVAILABLE.value
        provider.last_error = None
        provider.consecutive_failures = 0
    else:
        provider.status = ProviderStatus.UNAVAILABLE.value if error and "unreachable" in error.lower() else ProviderStatus.ERROR.value
        provider.last_error = (error or "")[:500]
        provider.consecutive_failures += 1
    if latency_ms is not None:
        provider.last_latency_ms = latency_ms


def _record_failure_isolated(provider_id: uuid.UUID, error: str) -> None:
    """Persist provider health in its own transaction: the caller's transaction
    is usually rolled back when the provider error propagates."""
    from nemesis.core.database import session_scope

    try:
        with session_scope() as s:
            # Never wait on a row lock held by the caller's own (still open) transaction.
            s.execute(text("SET LOCAL lock_timeout = '1000ms'"))
            provider = s.get(AIProvider, provider_id, with_for_update=True)
            if provider is not None:
                _record_status(provider, False, error)
    except Exception:  # health bookkeeping must never mask the real error
        logger.warning("provider_status_write_skipped", exc_info=True)


def discover_models(session: Session, provider: AIProvider) -> list[str]:
    reason = cost_block_reason(provider)
    if reason:
        raise PaidProviderBlockedError(reason)
    try:
        models = adapter_for(provider).list_models()
    except ProviderError as exc:
        _record_status(provider, False, exc.message)
        raise
    provider.discovered_models = models
    _record_status(provider, True)
    return models


def test_connection(session: Session, provider: AIProvider, model: str | None = None) -> dict:
    """Real connectivity test: model discovery + one tiny completion."""
    result: dict = {"provider": provider.name, "models": [], "completion_ok": False}
    reason = cost_block_reason(provider)
    if reason:
        # No network call at all to a paid / unknown-cost provider while paid services are disabled.
        result.update(error_code="paid_provider_blocked", error=reason)
        return result
    adapter = adapter_for(provider)
    try:
        result["models"] = adapter.list_models()
        provider.discovered_models = result["models"]
        target = model or provider.default_model or (result["models"][0] if result["models"] else None)
        if not target:
            raise NoProviderError("Provider reports no models")
        resp = adapter.chat(ChatRequest(model=target, max_tokens=64, temperature=0,
                                        messages=[Message("user", "Reply with the single word: ready")]))
        provider.total_requests += 1
        provider.total_input_tokens += resp.input_tokens
        provider.total_output_tokens += resp.output_tokens
        result.update(completion_ok=True, model=target, latency_ms=resp.latency_ms,
                      sample=strip_private_reasoning(resp.text)[:80], input_tokens=resp.input_tokens,
                      output_tokens=resp.output_tokens)
        _record_status(provider, True, latency_ms=resp.latency_ms)
    except ProviderError as exc:
        _record_status(provider, False, exc.message)
        result.update(error_code=exc.code, error=exc.message)
    return result


# --------------------------------------------------------------------------- invocation


@dataclass
class CallStats:
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    retries: int = 0

    def add(self, resp: ChatResponse) -> None:
        self.model_calls += 1
        self.input_tokens += resp.input_tokens
        self.output_tokens += resp.output_tokens
        self.latency_ms += resp.latency_ms


@dataclass
class Brain:
    """A resolved (provider, model) pair for one agent."""

    provider: AIProvider
    model: str
    adapter: Adapter


def resolve_brain(session: Session, agent: Agent) -> Brain:
    if not agent.is_intelligent:
        raise NoProviderError("This is an ordinary simulated creature; it has no AI runtime")
    if agent.provider_id is None:
        raise NoProviderError("No AI provider is assigned: this agent cannot currently perform AI reasoning")
    provider = session.get(AIProvider, agent.provider_id)
    if provider is None or not provider.enabled:
        raise NoProviderError("The assigned AI provider is missing or disabled: this agent cannot currently reason")
    reason = cost_block_reason(provider)
    if reason:
        raise PaidProviderBlockedError(reason)
    model = agent.model_name or provider.default_model
    if not model:
        raise NoProviderError("No model is selected for this agent")
    return Brain(provider=provider, model=model, adapter=adapter_for(provider))


CANCEL_POLL_SECONDS = 1.0


class UpstreamAbandonedError(CancelledError):
    """Cancellation arrived while a model call was in flight.

    HTTP model APIs offer no reliable server-side cancel, so the call is
    *abandoned*: its result is discarded, no further tool action happens and
    the job is marked ``cancel_state='abandoned_upstream_model_call'``. The
    upstream server may keep computing until its own timeout."""

    code = "cancelled_upstream_abandoned"


def _chat_cancellable(brain: Brain, request: ChatRequest, cancel: CancelCheck | None) -> ChatResponse:
    if cancel is None:
        return brain.adapter.chat(request)
    box: dict[str, Any] = {}
    done = threading.Event()

    def call() -> None:
        try:
            box["resp"] = brain.adapter.chat(request)
        except BaseException as exc:  # re-raised in the caller thread
            box["exc"] = exc
        finally:
            done.set()

    threading.Thread(target=call, name="nemesis-model-call", daemon=True).start()
    while not done.wait(CANCEL_POLL_SECONDS):
        if cancel():
            raise UpstreamAbandonedError("Execution cancelled while a model call was running; the upstream call was abandoned")
    if "exc" in box:
        raise box["exc"]
    return box["resp"]


def _call_once(
    session: Session, brain: Brain, agent_id: uuid.UUID | None, request: ChatRequest, stats: CallStats,
    max_model_calls: int, cancel: CancelCheck | None,
) -> ChatResponse:
    """One model call with transport retries. Each attempt is budgeted."""
    attempt = 0
    while True:
        if cancel and cancel():
            raise CancelledError("Execution cancelled")
        if stats.model_calls >= max_model_calls:
            raise budget.BudgetExceededError("Model call limit for this cycle reached")
        budget.check_model_call(session, agent_id)
        try:
            resp = _chat_cancellable(brain, request, cancel)
        except CancelledError:
            # The upstream call was abandoned; it is still counted against the budget.
            budget.charge_model_call(session, agent_id, 0)
            stats.model_calls += 1
            raise
        except ProviderError as exc:
            budget.charge_model_call(session, agent_id, 0)
            stats.model_calls += 1
            _record_status(brain.provider, False, exc.message)
            _record_failure_isolated(brain.provider.id, exc.message)
            if exc.retryable and attempt < brain.provider.max_retries:
                attempt += 1
                stats.retries += 1
                time.sleep(min(2**attempt, 10))
                continue
            raise
        stats.add(resp)
        brain.provider.total_requests += 1
        brain.provider.total_input_tokens += resp.input_tokens
        brain.provider.total_output_tokens += resp.output_tokens
        _record_status(brain.provider, True, latency_ms=resp.latency_ms)
        budget.charge_model_call(session, agent_id, resp.input_tokens + resp.output_tokens)
        return resp


def generate_structured(
    session: Session,
    brain: Brain,
    schema: type[T],
    messages: list[Message],
    *,
    agent_id: uuid.UUID | None,
    stats: CallStats,
    max_model_calls: int,
    max_tokens: int = 768,
    temperature: float = 0.3,
    validation_retries: int = 1,
    cancel: CancelCheck | None = None,
) -> T:
    """Ask the model for output matching ``schema``; validate strictly.

    Model output is untrusted data: it is parsed into a Pydantic model and
    nothing else. On invalid output we retry (bounded) with the error fed back.
    """
    json_schema = inline_schema(schema)
    convo = list(messages)
    last_error = "no output"
    for _ in range(validation_retries + 1):
        resp = _call_once(session, brain, agent_id, ChatRequest(model=brain.model, messages=convo, max_tokens=max_tokens,
                                                                 temperature=temperature, json_schema=json_schema),
                          stats, max_model_calls, cancel)
        try:
            return schema.model_validate(extract_json(resp.text))
        except (ValueError, ValidationError) as exc:
            last_error = str(exc)[:500]
            logger.warning("structured_output_invalid", extra={"schema": schema.__name__, "error": last_error[:200]})
            convo = convo + [
                Message("assistant", strip_private_reasoning(resp.text)[:2000]),
                Message("user", f"That output was invalid ({last_error[:300]}). Reply ONLY with JSON matching the schema."),
            ]
    raise StructuredOutputError(f"Model output did not match {schema.__name__}: {last_error[:300]}")


def generate_text(
    session: Session,
    brain: Brain,
    messages: list[Message],
    *,
    agent_id: uuid.UUID | None,
    stats: CallStats,
    max_model_calls: int,
    max_tokens: int = 1200,
    temperature: float = 0.2,
    cancel: CancelCheck | None = None,
) -> str:
    """Free-text model output (e.g. source code). The caller validates it."""
    resp = _call_once(session, brain, agent_id, ChatRequest(model=brain.model, messages=list(messages),
                                                            max_tokens=max_tokens, temperature=temperature),
                      stats, max_model_calls, cancel)
    return strip_private_reasoning(resp.text)
