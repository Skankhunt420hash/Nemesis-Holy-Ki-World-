import itertools

import pytest

from nemesis.agents.interfaces import (
    DenyAllPermissionChecker,
    ExecutionBudget,
    ExecutionContext,
    LLMProvider,
    ToolExecutor,
)
from nemesis.agents.lifecycle import (
    RUNTIME_ONLY_TARGETS,
    TRANSITIONS,
    TransitionActor,
    actor_may_enter,
    can_transition,
    is_terminal,
)
from nemesis.agents.service import get_agent, transition_agent
from nemesis.core.database import session_scope
from nemesis.core.errors import InvalidTransitionError
from nemesis.domain.enums import AgentLifecycleState as S

A = "/api/v1/agents"


# ----------------------------------------------------------- state machine (unit)


def test_every_state_has_transition_rules():
    assert set(TRANSITIONS) == set(S)


def test_archived_is_terminal_and_only_terminal():
    assert [s for s in S if is_terminal(s)] == [S.ARCHIVED]


@pytest.mark.parametrize("current,target", list(itertools.product(S, S)))
def test_transition_table(current, target):
    assert can_transition(current, target) == (target in TRANSITIONS[current])


def test_expected_core_paths():
    assert can_transition(S.CREATED, S.IDLE)
    assert can_transition(S.IDLE, S.QUEUED)
    assert can_transition(S.QUEUED, S.THINKING)
    assert can_transition(S.THINKING, S.WAITING_FOR_APPROVAL)
    assert can_transition(S.WAITING_FOR_APPROVAL, S.EXECUTING)
    assert can_transition(S.EXECUTING, S.COMPLETED)
    assert not can_transition(S.CREATED, S.EXECUTING)
    assert not can_transition(S.ARCHIVED, S.IDLE)
    assert not can_transition(S.COMPLETED, S.EXECUTING)


def test_actor_restrictions():
    for target in RUNTIME_ONLY_TARGETS:
        assert not actor_may_enter(TransitionActor.USER, target)
        assert actor_may_enter(TransitionActor.RUNTIME, target)
    assert actor_may_enter(TransitionActor.USER, S.PAUSED)
    assert actor_may_enter(TransitionActor.SYSTEM, S.PAUSED)
    assert not actor_may_enter(TransitionActor.SYSTEM, S.EXECUTING)


def test_default_permission_checker_denies_everything():
    ctx = ExecutionContext(agent_id=__import__("uuid").uuid4(), task_id=None, granted_capabilities=frozenset({"x"}),
                           budget=ExecutionBudget())
    assert DenyAllPermissionChecker().check(ctx, "x") is False


def test_protocols_are_runtime_checkable():
    class Fake:
        name = "fake"
        adapter_version = "0"
        is_paid = False

        def available(self):
            return False

        def complete(self, request, ctx):
            raise NotImplementedError

    assert isinstance(Fake(), LLMProvider)
    assert not isinstance(Fake(), ToolExecutor)


# ----------------------------------------------------------- API


def new_agent(client, headers, **kw):
    kw.setdefault("name", "Ada")
    resp = client.post(A, json=kw, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_agent_record(client, operator):
    agent = new_agent(client, operator, species="chicken", identity={"personality": {"curiosity": "high"}})
    assert agent["lifecycle_state"] == "created"
    assert agent["species"] == "chicken" and agent["is_intelligent"] is True
    assert agent["identity"]["display_name"] == "Ada"
    history = client.get(f"{A}/{agent['id']}/transitions", headers=operator).json()
    assert [(h["from_state"], h["to_state"]) for h in history] == [(None, "created")]


def test_create_agent_invalid(client, operator):
    assert client.post(A, json={"name": ""}, headers=operator).status_code == 422
    assert client.post(A, json={"name": "a", "species": "Big Cow!"}, headers=operator).status_code == 422
    resp = client.post(A, json={"name": "a", "home_world_id": "00000000-0000-0000-0000-000000000000"}, headers=operator)
    assert resp.status_code == 404


def test_valid_administrative_transitions_are_persisted(client, operator):
    agent = new_agent(client, operator)
    for target in ["idle", "paused", "idle", "archived"]:
        resp = client.post(f"{A}/{agent['id']}/transitions", json={"to_state": target, "reason": "test"}, headers=operator)
        assert resp.status_code == 201, resp.text
    assert client.get(f"{A}/{agent['id']}", headers=operator).json()["lifecycle_state"] == "archived"
    history = client.get(f"{A}/{agent['id']}/transitions", headers=operator).json()
    assert [h["to_state"] for h in history] == ["created", "idle", "paused", "idle", "archived"]
    assert all(h["actor_type"] == "user" for h in history)


def test_invalid_transition_rejected(client, operator):
    agent = new_agent(client, operator)
    resp = client.post(f"{A}/{agent['id']}/transitions", json={"to_state": "paused"}, headers=operator)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "invalid_transition"


def test_users_cannot_fabricate_work_states(client, operator):
    agent = new_agent(client, operator)
    client.post(f"{A}/{agent['id']}/transitions", json={"to_state": "idle"}, headers=operator)
    resp = client.post(f"{A}/{agent['id']}/transitions", json={"to_state": "queued"}, headers=operator)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "runtime_only_state"


def test_unknown_state_rejected(client, operator):
    agent = new_agent(client, operator)
    assert client.post(f"{A}/{agent['id']}/transitions", json={"to_state": "omnipotent"}, headers=operator).status_code == 422


def test_viewer_cannot_create_or_transition(client, operator, viewer):
    assert client.post(A, json={"name": "x"}, headers=viewer).status_code == 403
    agent = new_agent(client, operator)
    assert client.post(f"{A}/{agent['id']}/transitions", json={"to_state": "idle"}, headers=viewer).status_code == 403


def test_lifecycle_events_recorded(client, operator):
    agent = new_agent(client, operator)
    client.post(f"{A}/{agent['id']}/transitions", json={"to_state": "idle"}, headers=operator)
    items = client.get(f"/api/v1/events?agent_id={agent['id']}", headers=operator).json()["items"]
    assert [e["event_type"] for e in items] == ["agent.lifecycle_changed", "agent.created"]
    assert items[0]["payload"]["from"] == "created" and items[0]["payload"]["to"] == "idle"


def test_runtime_transition_service_and_emergency_stop(client, owner):
    import uuid as _uuid

    agent = new_agent(client, owner)
    agent_id = _uuid.UUID(agent["id"])
    with session_scope() as s:
        a = get_agent(s, agent_id)
        transition_agent(s, a, S.IDLE, actor=TransitionActor.RUNTIME)
        transition_agent(s, a, S.QUEUED, actor=TransitionActor.RUNTIME)
        transition_agent(s, a, S.THINKING, actor=TransitionActor.RUNTIME)
    with session_scope() as s:
        with pytest.raises(InvalidTransitionError):
            transition_agent(s, get_agent(s, agent_id), S.ARCHIVED, actor=TransitionActor.RUNTIME)

    resp = client.post("/api/v1/admin/emergency-stop", json={"reason": "drill"}, headers=owner)
    assert resp.status_code == 200 and resp.json()["paused_agent_ids"] == [agent["id"]]
    assert client.get(f"{A}/{agent['id']}", headers=owner).json()["lifecycle_state"] == "paused"
    history = client.get(f"{A}/{agent['id']}/transitions", headers=owner).json()
    assert history[-1]["actor_type"] == "system"
    events = client.get("/api/v1/events?event_type=security.emergency_stop", headers=owner).json()["items"]
    assert events[0]["severity"] == "critical"


def test_operator_cannot_emergency_stop(client, operator):
    assert client.post("/api/v1/admin/emergency-stop", json={"reason": "x"}, headers=operator).status_code == 403
