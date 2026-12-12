"""REAL model integration tests (no mocks).

Skipped unless a real OpenAI-compatible or Ollama endpoint is configured:

    NEMESIS_REAL_PROVIDER_URL=http://127.0.0.1:8081/v1
    NEMESIS_REAL_PROVIDER_MODEL=qwen3-1.7b
    NEMESIS_REAL_PROVIDER_KIND=openai_compatible        # or ollama
    NEMESIS_REAL_PROVIDER_STRUCTURED=json_object_schema # json_schema | json_object_schema | prompt_only

These tests make genuine model calls and are slow on CPU.
"""

from __future__ import annotations

import os

import pytest

from tests.genesis_support import A, P, make_agent, run_worker_once

URL = os.environ.get("NEMESIS_REAL_PROVIDER_URL")
pytestmark = pytest.mark.skipif(not URL, reason="NEMESIS_REAL_PROVIDER_URL not set: real-model tests skipped")


@pytest.fixture
def real_provider(client, owner):
    resp = client.post(P, json={
        "name": "real-local", "kind": os.environ.get("NEMESIS_REAL_PROVIDER_KIND", "openai_compatible"), "base_url": URL,
        "default_model": os.environ.get("NEMESIS_REAL_PROVIDER_MODEL"), "timeout_seconds": 300, "max_retries": 1,
        "structured_output": os.environ.get("NEMESIS_REAL_PROVIDER_STRUCTURED", "json_schema"),
    }, headers=owner)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_real_connection(client, owner, real_provider):
    result = client.post(f"{P}/{real_provider['id']}/test", json={}, headers=owner).json()
    assert result["completion_ok"] is True, result
    assert result["models"]


def test_real_cycle_and_chat(client, owner, real_provider):
    agent = make_agent(client, owner, name="REAL TEST AGENT", provider_id=real_provider["id"], performance_mode="normal",
                       goals=[{"title": "Outline how to start an AI photography studio",
                               "category": "business_development"}])
    aid = agent["id"]
    assert client.post(f"{A}/{aid}/cycles", headers=owner).status_code == 202
    run_worker_once()
    cycle = client.get(f"{A}/{aid}/cycles", headers=owner).json()[0]
    # A small local model may still produce invalid output; the engine must then fail safely.
    assert cycle["status"] in ("completed", "failed", "budget_exceeded"), cycle
    assert cycle["model_calls"] >= 1 and cycle["input_tokens"] > 0, cycle
    if cycle["status"] == "completed":
        detail = client.get(f"{A}/{aid}/cycles/{cycle['id']}", headers=owner).json()
        assert detail["decision"]["plan"]["steps"]
        assert detail["evaluation"]["summary"]

    conv = client.post(f"{A}/{aid}/conversations", json={}, headers=owner).json()
    resp = client.post(f"{A}/{aid}/conversations/{conv['id']}/messages",
                       json={"content": "In one sentence, what is your current goal?"}, headers=owner)
    assert resp.status_code == 201, resp.text
    assert resp.json()["agent_message"]["content"].strip()
