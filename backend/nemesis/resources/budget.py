"""Per-agent and global resource budgets (rolling periods).

Every model call and capability call is checked *before* it happens and
charged after. Rows are locked (SELECT ... FOR UPDATE) so concurrent cycles
cannot overspend.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.core.config import get_settings
from nemesis.core.errors import AppError
from nemesis.core.time import utcnow
from nemesis.domain.enums import BudgetScope
from nemesis.domain.models import ResourceBudget


class BudgetExceededError(AppError):
    status_code = 429
    code = "budget_exceeded"


@dataclass(frozen=True)
class BudgetUsage:
    max_model_calls: int
    used_model_calls: int
    max_llm_tokens: int
    used_llm_tokens: int
    max_tool_calls: int
    used_tool_calls: int


def _roll(budget: ResourceBudget) -> None:
    if budget.period_seconds and budget.period_started_at <= utcnow() - timedelta(seconds=budget.period_seconds):
        budget.used_model_calls = 0
        budget.used_llm_tokens = 0
        budget.used_tool_calls = 0
        budget.used_runtime_seconds = 0
        budget.used_cost_cents = 0
        budget.period_started_at = utcnow()


def _get(session: Session, scope: BudgetScope, scope_id: uuid.UUID | None, lock: bool) -> ResourceBudget | None:
    stmt = select(ResourceBudget).where(ResourceBudget.scope_type == scope.value)
    stmt = stmt.where(ResourceBudget.scope_id.is_(None) if scope_id is None else ResourceBudget.scope_id == scope_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalar(stmt)


def global_budget(session: Session, lock: bool = False) -> ResourceBudget:
    budget = _get(session, BudgetScope.GLOBAL, None, lock)
    if budget is None:
        s = get_settings()
        budget = ResourceBudget(
            scope_type=BudgetScope.GLOBAL.value,
            scope_id=None,
            max_model_calls=s.global_daily_model_calls,
            max_llm_tokens=s.global_daily_tokens,
            max_tool_calls=0,  # 0 = unlimited for capability calls at global scope
            period_seconds=86_400,
            period_started_at=utcnow(),
        )
        session.add(budget)
        session.flush()
    _roll(budget)
    return budget


def agent_budget(session: Session, agent_id: uuid.UUID, lock: bool = False) -> ResourceBudget:
    budget = _get(session, BudgetScope.AGENT, agent_id, lock)
    if budget is None:
        budget = create_agent_budget(session, agent_id)
    _roll(budget)
    return budget


def create_agent_budget(session: Session, agent_id: uuid.UUID) -> ResourceBudget:
    s = get_settings()
    budget = ResourceBudget(
        scope_type=BudgetScope.AGENT.value,
        scope_id=agent_id,
        max_model_calls=s.default_agent_daily_model_calls,
        max_llm_tokens=s.default_agent_daily_tokens,
        max_tool_calls=s.default_agent_daily_capability_calls,
        period_seconds=86_400,
        period_started_at=utcnow(),
    )
    session.add(budget)
    session.flush()
    return budget


def _exhausted(b: ResourceBudget) -> str | None:
    if b.max_model_calls and b.used_model_calls >= b.max_model_calls:
        return "model call budget exhausted"
    if b.max_llm_tokens and b.used_llm_tokens >= b.max_llm_tokens:
        return "token budget exhausted"
    return None


def check_model_call(session: Session, agent_id: uuid.UUID | None) -> None:
    """Raise BudgetExceededError if a model call is not allowed right now.

    The check does not lock (no row lock may be held during a slow model call);
    charging locks briefly afterwards. Worst-case overspend is bounded by the
    number of concurrently running cycles (one call each).
    """
    reason = _exhausted(global_budget(session))
    if reason:
        raise BudgetExceededError(f"Global {reason}")
    if agent_id is not None:
        reason = _exhausted(agent_budget(session, agent_id))
        if reason:
            raise BudgetExceededError(f"Agent {reason}")


def check_capability_call(session: Session, agent_id: uuid.UUID) -> None:
    b = agent_budget(session, agent_id, lock=True)
    if b.max_tool_calls and b.used_tool_calls >= b.max_tool_calls:
        raise BudgetExceededError("Agent capability call budget exhausted")


def charge_model_call(session: Session, agent_id: uuid.UUID | None, tokens: int) -> None:
    for b in [global_budget(session, lock=True)] + ([agent_budget(session, agent_id, lock=True)] if agent_id else []):
        b.used_model_calls += 1
        b.used_llm_tokens += max(tokens, 0)


def charge_capability_call(session: Session, agent_id: uuid.UUID) -> None:
    agent_budget(session, agent_id, lock=True).used_tool_calls += 1


def charge_runtime(session: Session, agent_id: uuid.UUID, seconds: int) -> None:
    agent_budget(session, agent_id, lock=True).used_runtime_seconds += max(seconds, 0)


def model_calls_available(session: Session, agent_id: uuid.UUID) -> bool:
    try:
        check_model_call(session, agent_id)
    except BudgetExceededError:
        return False
    return True
