"""Helpers for Genesis Engine tests.

Everything here that produces "model output" is a MOCK (MockTestAdapter) used
only to exercise plumbing: validation, persistence, limits and security. It
says nothing about real intelligence. Real-model tests live in
``test_real_provider.py`` and are skipped unless a real endpoint is configured.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from nemesis.brain.adapters import ChatRequest, MockTestAdapter

A = "/api/v1/agents"
P = "/api/v1/providers"

_SCHEMA_RE = re.compile(r"schema '(\w+)'")


def schema_of(request: ChatRequest) -> str:
    for m in reversed(list(request.messages)):
        found = _SCHEMA_RE.search(m.content)
        if found:
            return found.group(1)
    return "unknown"


def decision(goal_id: str | None = None, operations: list[dict[str, Any]] | None = None,
             steps: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "summary": "Investigate the photography market",
        "selected_goal_id": goal_id,
        "rationale": "Highest priority goal",
        "plan": {"objective": "Assess an AI photography company",
                 "steps": steps or [{"description": "Review my memories", "capability": "memory.search"},
                                    {"description": "Research competitors online", "capability": "web.research"}],
                 "success_criteria": "A documented plan"},
        "operations": operations if operations is not None else [
            {"capability": "memory.search", "arguments": {"query": "photography"}},
            {"capability": "capability.request", "arguments": {"capability_name": "image.generate",
                                                                "description": "Generate sample photos",
                                                                "justification": "Needed for a portfolio"}},
        ],
        "confidence": 0.6,
    }


def evaluation(**over: Any) -> dict[str, Any]:
    data = {
        "outcome": "partial", "summary": "Plan drafted; research tools missing", "goal_progress": 20,
        "goal_completed": False, "lessons": ["Record missing tools early"],
        "limitations": [{"type": "missing_tool", "description": "No web research"}],
        "improvement_proposal": {
            "limitation_type": "missing_tool", "limitation": "Cannot research the market",
            "evidence": ["web.research is not registered"], "proposed_improvement": "Add a sandboxed web research capability",
            "required_capabilities": ["web.research"], "expected_benefit": "Grounded market analysis",
            "required_resources": "Network-isolated fetcher", "risks": "Untrusted content",
            "validation_criteria": ["Cites at least 3 sources"],
        },
        "next_step": "idle",
    }
    data.update(over)
    return data


class MockBrain:
    """Scripted MOCK responses keyed by the requested schema name."""

    def __init__(self) -> None:
        self.responses: dict[str, list[Any]] = {}
        self.hook: Callable[[ChatRequest], None] | None = None
        MockTestAdapter.calls = []
        MockTestAdapter.script = self

    def set(self, schema: str, *items: Any) -> None:
        self.responses[schema] = list(items)

    def __call__(self, request: ChatRequest) -> str:
        if self.hook:
            self.hook(request)
        name = schema_of(request)
        queue = self.responses.get(name)
        if not queue:
            raise AssertionError(f"MOCK has no scripted response for schema {name}")
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item)

    @property
    def calls(self) -> list[ChatRequest]:
        return MockTestAdapter.calls


def make_mock_provider(client, owner, name: str = "mock-test") -> dict[str, Any]:
    resp = client.post(P, json={"name": name, "kind": "mock_test", "base_url": "http://mock.invalid",
                                "default_model": "mock-model", "max_retries": 0}, headers=owner)
    assert resp.status_code == 201, resp.text
    return resp.json()


def make_agent(client, headers, **kw: Any) -> dict[str, Any]:
    resp = client.post(A, json=kw, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def run_worker_once() -> dict[str, int]:
    from nemesis.scheduler.worker import Worker

    worker = Worker(worker_id="test-worker")
    try:
        return worker.tick(wait=True)
    finally:
        worker.pool.shutdown(wait=True)
