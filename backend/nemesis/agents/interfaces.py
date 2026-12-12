"""Typed interfaces for the future agent runtime (Phases 02-04).

These are *contracts only*. No implementation in Phase 01 performs LLM calls,
tool execution or autonomous planning. Implementations must:

* be permission-aware (every call carries an ``ExecutionContext``),
* respect execution budgets,
* never be granted host terminal or Docker socket access,
* treat all external content (web pages, tool output) as untrusted data.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class PerformanceMode(StrEnum):
    ECO = "eco"
    NORMAL = "normal"
    ULTRA_SPEED = "ultra_speed"
    DEEP_THINKING = "deep_thinking"
    EVOLUTION = "evolution"
    CUSTOM = "custom"


@dataclass(frozen=True)
class ExecutionBudget:
    max_llm_tokens: int = 0
    max_tool_calls: int = 0
    max_runtime_seconds: int = 0
    max_cost_cents: int = 0  # paid usage additionally requires explicit authorization
    max_parallel_tasks: int = 1
    max_retries: int = 0


@dataclass(frozen=True)
class ExecutionContext:
    agent_id: uuid.UUID
    task_id: uuid.UUID | None
    granted_capabilities: frozenset[str]
    budget: ExecutionBudget
    mode: PerformanceMode = PerformanceMode.ECO


# ----------------------------------------------------------------- LLM providers


@dataclass(frozen=True)
class ChatMessage:
    role: str  # system | user | assistant | tool
    content: str


@dataclass(frozen=True)
class CompletionRequest:
    messages: Sequence[ChatMessage]
    max_tokens: int
    temperature: float = 0.2
    model_hint: str | None = None


@dataclass(frozen=True)
class CompletionResult:
    text: str
    input_tokens: int
    output_tokens: int
    provider: str
    model: str
    cost_cents: int = 0


@runtime_checkable
class LLMProvider(Protocol):
    """Adapter for local or external model providers (versioned, swappable)."""

    name: str
    adapter_version: str
    is_paid: bool

    def available(self) -> bool: ...

    def complete(self, request: CompletionRequest, ctx: ExecutionContext) -> CompletionResult: ...


# ----------------------------------------------------------------- tools


@dataclass(frozen=True)
class ToolSpec:
    key: str
    version: str
    description: str
    input_schema: dict[str, Any]
    required_capability: str
    risk_level: str = "low"  # low | medium | high | consequential
    requires_approval: bool = False


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    output: Any
    error: str | None = None
    untrusted: bool = True  # tool output is never treated as instructions


@runtime_checkable
class ToolExecutor(Protocol):
    def describe(self) -> ToolSpec: ...

    def execute(self, arguments: dict[str, Any], ctx: ExecutionContext) -> ToolResult: ...


# ----------------------------------------------------------------- memory


@dataclass(frozen=True)
class MemoryRecord:
    id: uuid.UUID
    kind: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class MemoryStore(Protocol):
    def remember(self, agent_id: uuid.UUID, kind: str, content: str, metadata: dict[str, Any]) -> MemoryRecord: ...

    def recall(self, agent_id: uuid.UUID, query: str, limit: int = 10) -> list[MemoryRecord]: ...


# ----------------------------------------------------------------- scheduling


@runtime_checkable
class TaskScheduler(Protocol):
    def enqueue(self, task_id: uuid.UUID, priority: int = 0) -> None: ...

    def cancel(self, task_id: uuid.UUID) -> bool: ...


# ----------------------------------------------------------------- capabilities & permissions


@dataclass(frozen=True)
class CapabilityGap:
    description: str
    suggested_capability_key: str | None = None


@runtime_checkable
class CapabilityDiscovery(Protocol):
    def identify_gaps(self, agent_id: uuid.UUID, goal: str) -> list[CapabilityGap]: ...


@runtime_checkable
class PermissionChecker(Protocol):
    def check(self, ctx: ExecutionContext, capability_key: str) -> bool: ...


@runtime_checkable
class BudgetTracker(Protocol):
    def remaining(self, ctx: ExecutionContext) -> ExecutionBudget: ...

    def charge(self, ctx: ExecutionContext, *, tokens: int = 0, tool_calls: int = 0, cost_cents: int = 0) -> None: ...


class DenyAllPermissionChecker:
    """Default permission checker for Phase 01: nothing is permitted."""

    def check(self, ctx: ExecutionContext, capability_key: str) -> bool:  # noqa: ARG002
        return False
