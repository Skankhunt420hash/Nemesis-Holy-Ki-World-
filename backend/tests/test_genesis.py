"""Genesis Engine: creation, DNA, memory, goals, clone, location, RBAC."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from nemesis.core.database import session_scope
from nemesis.domain.models import AgentMemory, AuditLog, ResourceBudget, SystemEvent
from tests.conftest import reset_engine
from tests.genesis_support import A, make_agent

WORLDS = "/api/v1/worlds"


def world(client, headers, name="Terra Nova"):
    resp = client.post(WORLDS, json={"name": name}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


# ----------------------------------------------------------------- creation


def test_create_agent_with_generated_name_and_defaults(client, owner):
    agent = make_agent(client, owner, species="robot")
    assert agent["name_generated"] is True and agent["name"]
    assert agent["performance_mode"] == "eco" and agent["autonomy_enabled"] is False
    assert agent["schedule_status"] == "inactive" and agent["generation"] == 0
    assert agent["workspace_ref"] == f"workspace/{agent['id']}"
    dna = client.get(f"{A}/{agent['id']}/dna", headers=owner).json()
    assert dna["version"] == 1 and dna["source"] == "genesis"
    caps = client.get(f"{A}/{agent['id']}/capabilities", headers=owner).json()
    assert {c["id"] for c in caps if c["granted"]} == {
        "profile.read", "memory.read_own", "memory.search", "goal.create", "task.propose", "message.send",
        "capability.request", "improvement.propose"}
    mems = client.get(f"{A}/{agent['id']}/memories", headers=owner).json()
    assert len(mems) == 1 and mems[0]["trust"] == "system_observed"
    budget = client.get(f"{A}/{agent['id']}/budget", headers=owner).json()
    assert budget["max_model_calls"] > 0 and budget["used_model_calls"] == 0
    assert budget["paid_services_allowed"] is False
    reasoning = client.get(f"{A}/{agent['id']}/reasoning", headers=owner).json()
    assert reasoning["can_reason"] is False and "No AI provider" in reasoning["reason"]
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "agent.create")) == 1
        assert s.scalar(select(func.count()).select_from(SystemEvent).where(SystemEvent.event_type == "agent.created")) == 1


def test_create_full_identity_with_world_goals_and_dna(client, owner):
    w = world(client, owner)
    agent = make_agent(
        client, owner, name="ORION C-63", species="human", home_world_id=w["id"], specialization="entrepreneur",
        potential_specializations=["photography", "marketing"],
        identity={"personality": {"openness": 0.9}, "appearance": {"eyes": "blue"}, "biography": "Born in the lab",
                  "communication_style": "concise", "interests": ["photography"], "motivations": ["build"]},
        dna={"entrepreneurial_orientation": 0.95, "professional_interests": ["AI photography"]},
        goals=[{"title": "Investigate an AI photography company", "category": "business_development", "priority": 9}],
        performance_mode="normal", budget={"daily_model_calls": 30, "daily_tokens": 50000, "daily_capability_calls": 50},
    )
    assert agent["dimension_id"] is not None and agent["home_world_id"] == w["id"]
    assert agent["identity"]["communication_style"] == "concise"
    dna = client.get(f"{A}/{agent['id']}/dna", headers=owner).json()
    assert dna["traits"]["entrepreneurial_orientation"] == 0.95
    goals = client.get(f"{A}/{agent['id']}/goals", headers=owner).json()
    assert goals[0]["status"] == "active" and goals[0]["source"] == "owner"
    assert client.get(f"{A}/{agent['id']}/budget", headers=owner).json()["max_model_calls"] == 30
    listing = client.get(A, params={"q": "orion", "species": "human"}, headers=owner)
    assert listing.headers["X-Total-Count"] == "1"
    assert client.get(f"/api/v1/worlds/{w['id']}/agents", headers=owner).json()[0]["id"] == agent["id"]


def test_simulated_creature_has_no_cognition(client, owner):
    cow = make_agent(client, owner, name="Bessie", species="cow", is_intelligent=False)
    assert cow["is_intelligent"] is False
    assert client.get(f"{A}/{cow['id']}/dna", headers=owner).json()["error"]["code"] == "not_intelligent"
    resp = client.post(A, json={"name": "x", "is_intelligent": False, "goals": [
        {"title": "think hard", "category": "learning"}]}, headers=owner)
    assert resp.json()["error"]["code"] == "not_intelligent"
    assert client.post(f"{A}/{cow['id']}/cycles", headers=owner).json()["error"]["code"] == "no_ai_provider"


def test_species_presets_and_modes_catalogue(client, viewer):
    species = client.get("/api/v1/genesis/species", headers=viewer).json()
    assert {"human", "robot", "alien", "chicken", "cow"} <= set(species["presets"])
    modes = client.get("/api/v1/genesis/modes", headers=viewer).json()["modes"]
    assert set(modes) == {"eco", "normal", "ultra_speed", "deep_thinking", "evolution", "custom"}
    assert modes["deep_thinking"]["plan_review"] is True and modes["evolution"]["evolution_focus"] is True


def test_custom_mode_limits_are_validated_and_clamped(client, owner):
    resp = client.post(A, json={"name": "c", "performance_mode": "custom", "custom_limits": {"max_model_calls": 0}},
                       headers=owner)
    assert resp.json()["error"]["code"] == "invalid_custom_limits"
    agent = make_agent(client, owner, name="c2", performance_mode="custom", custom_limits={"max_model_calls": 99})
    assert agent["performance_mode"] == "custom"


def test_update_agent(client, owner):
    agent = make_agent(client, owner, name="Ada")
    resp = client.patch(f"{A}/{agent['id']}", json={"name": "Ada Prime", "performance_mode": "deep_thinking",
                                                    "identity": {"biography": "updated"}}, headers=owner)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Ada Prime" and body["performance_mode"] == "deep_thinking"
    assert body["identity"]["biography"] == "updated"


def test_viewer_cannot_create_or_control(client, owner, viewer):
    agent = make_agent(client, owner, name="Ada")
    assert client.post(A, json={"name": "x"}, headers=viewer).status_code == 403
    assert client.post(f"{A}/{agent['id']}/pause", headers=viewer).status_code == 403
    assert client.get(f"{A}/{agent['id']}/memories", headers=viewer).status_code == 403
    assert client.get("/api/v1/providers", headers=viewer).status_code == 403


def test_population_limit(client, owner, monkeypatch):
    from nemesis.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_agents", 1)
    make_agent(client, owner, name="one")
    resp = client.post(A, json={"name": "two"}, headers=owner)
    assert resp.status_code == 429 or resp.json()["error"]["code"] == "limit_exceeded"


# ----------------------------------------------------------------- DNA


def test_dna_edit_history_export_import_copy(client, owner):
    a = make_agent(client, owner, name="A")
    b = make_agent(client, owner, name="B")
    dna = client.get(f"{A}/{a['id']}/dna", headers=owner).json()["traits"]
    dna["curiosity"] = 0.99
    v2 = client.put(f"{A}/{a['id']}/dna", json={"dna": dna, "note": "more curious"}, headers=owner).json()
    assert v2["version"] == 2 and v2["source"] == "edit"
    same = client.put(f"{A}/{a['id']}/dna", json={"dna": dna}, headers=owner).json()
    assert same["version"] == 2  # identical DNA is not a new version
    assert [h["version"] for h in client.get(f"{A}/{a['id']}/dna/history", headers=owner).json()] == [1, 2]

    exported = client.get(f"{A}/{a['id']}/dna/export", headers=owner).json()
    assert exported["format"] == "nemesis.digital-dna"
    imported = client.post(f"{A}/{b['id']}/dna/import", json=exported, headers=owner).json()
    assert imported["traits"]["curiosity"] == 0.99 and imported["source"] == "import"

    bad = client.post(f"{A}/{b['id']}/dna/import", json={"format": "other"}, headers=owner)
    assert bad.json()["error"]["code"] == "invalid_dna_document"
    out_of_range = {**exported, "dna": {**exported["dna"], "curiosity": 7}}
    assert client.post(f"{A}/{b['id']}/dna/import", json=out_of_range, headers=owner).json()["error"]["code"] == "invalid_dna_document"

    c = make_agent(client, owner, name="C")
    copied = client.post(f"{A}/{c['id']}/dna/copy-from/{a['id']}", headers=owner).json()
    assert copied["traits"]["curiosity"] == 0.99


def test_dna_has_no_weakness_fields():
    from nemesis.genesis.dna import DigitalDNA

    fields = set(DigitalDNA.model_fields)
    assert not {f for f in fields if any(w in f for w in ("weak", "flaw", "handicap", "penalty"))}


# ----------------------------------------------------------------- memory


def test_memory_crud_dedupe_search_export(client, owner):
    agent = make_agent(client, owner, name="Mem")
    aid = agent["id"]
    m1 = client.post(f"{A}/{aid}/memories", json={"kind": "semantic", "content": "Portrait photography sells well"},
                     headers=owner).json()
    assert m1["trust"] == "owner_provided" and m1["duplicate"] is False
    dup = client.post(f"{A}/{aid}/memories", json={"kind": "semantic", "content": "  portrait   PHOTOGRAPHY sells well "},
                      headers=owner).json()
    assert dup["duplicate"] is True and dup["id"] == m1["id"]
    client.post(f"{A}/{aid}/memories", json={"kind": "procedural", "content": "Always validate prices"}, headers=owner)
    hits = client.get(f"{A}/{aid}/memories/search", params={"q": "photography"}, headers=owner).json()
    assert hits[0]["id"] == m1["id"]
    sem = client.get(f"{A}/{aid}/memories", params={"kind": "semantic"}, headers=owner).json()
    assert [m["id"] for m in sem] == [m1["id"]]
    upd = client.patch(f"{A}/{aid}/memories/{m1['id']}", json={"importance": 0.9}, headers=owner).json()
    assert upd["importance"] == 0.9
    export = client.get(f"{A}/{aid}/memories/export", headers=owner).json()
    assert export["format"] == "nemesis.memories" and len(export["memories"]) == 3
    assert client.delete(f"{A}/{aid}/memories/{m1['id']}", headers=owner).status_code == 204
    assert client.get(f"{A}/{aid}/memories/search", params={"q": "portrait"}, headers=owner).json() == []


def test_memory_of_other_agent_is_not_reachable(client, owner):
    a = make_agent(client, owner, name="A")
    b = make_agent(client, owner, name="B")
    m = client.post(f"{A}/{a['id']}/memories", json={"kind": "semantic", "content": "secret plan"}, headers=owner).json()
    assert client.delete(f"{A}/{b['id']}/memories/{m['id']}", headers=owner).status_code == 404


# ----------------------------------------------------------------- goals


def test_goal_lifecycle_and_subgoals(client, owner):
    aid = make_agent(client, owner, name="G")["id"]
    g = client.post(f"{A}/{aid}/goals", json={"title": "Build a studio", "category": "business_development"}, headers=owner).json()
    assert g["status"] == "active"
    sub = client.post(f"{A}/{aid}/goals", json={"title": "Pick a niche", "category": "research",
                                                "parent_goal_id": g["id"]}, headers=owner).json()
    assert sub["parent_goal_id"] == g["id"]
    dup = client.post(f"{A}/{aid}/goals", json={"title": "Build a studio", "category": "business_development"}, headers=owner)
    assert dup.status_code == 409
    assert client.post(f"{A}/{aid}/goals/{g['id']}/status", json={"status": "suspended"}, headers=owner).json()["status"] == "suspended"
    done = client.post(f"{A}/{aid}/goals/{sub['id']}/status", json={"status": "completed"}, headers=owner).json()
    assert done["status"] == "completed" and done["progress"] == 100
    bad = client.post(f"{A}/{aid}/goals/{sub['id']}/status", json={"status": "active"}, headers=owner)
    assert bad.json()["error"]["code"] == "invalid_goal_transition"


# ----------------------------------------------------------------- clone


def test_clone_copies_selected_data_only(client, owner):
    parent = make_agent(client, owner, name="ORION", identity={"personality": {"bold": True}},
                        dna={"creativity": 0.91},
                        goals=[{"title": "Investigate photography", "category": "business_development"}])
    pid = parent["id"]
    client.post(f"{A}/{pid}/memories", json={"kind": "semantic", "content": "Market fact"}, headers=owner)
    client.post(f"{A}/{pid}/memories", json={"kind": "semantic", "content": "Owner bank details", "confidential": True},
                headers=owner)
    client.post(f"{A}/{pid}/memories", json={"kind": "procedural", "content": "A procedure"}, headers=owner)
    client.post(f"{A}/{pid}/capabilities/message.send/grant", headers=owner)

    resp = client.post(f"{A}/{pid}/clone", json={"name": "ORION II", "memory_kinds": ["semantic"],
                                                 "include_goals": True}, headers=owner)
    assert resp.status_code == 201, resp.text
    clone = resp.json()
    assert clone["id"] != pid and clone["parent_agent_id"] == pid and clone["generation"] == 1
    assert clone["autonomy_enabled"] is False and clone["identity"]["personality"] == {"bold": True}
    assert client.get(f"{A}/{clone['id']}/dna", headers=owner).json()["traits"]["creativity"] == 0.91
    contents = {m["content"] for m in client.get(f"{A}/{clone['id']}/memories", headers=owner).json()}
    assert "Market fact" in contents
    assert "Owner bank details" not in contents and "A procedure" not in contents
    assert [g["title"] for g in client.get(f"{A}/{clone['id']}/goals", headers=owner).json()] == ["Investigate photography"]
    budget = client.get(f"{A}/{clone['id']}/budget", headers=owner).json()
    assert budget["used_model_calls"] == 0
    lineage = client.get(f"{A}/{pid}/lineage", headers=owner).json()
    assert lineage["children"][0]["id"] == clone["id"]
    assert client.get(f"{A}/{clone['id']}/lineage", headers=owner).json()["ancestors"][0]["id"] == pid

    # Independent identity: changing the clone leaves the parent untouched.
    client.patch(f"{A}/{clone['id']}", json={"name": "Different"}, headers=owner)
    assert client.get(f"{A}/{pid}", headers=owner).json()["name"] == "ORION"
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(ResourceBudget).where(
            ResourceBudget.scope_id.in_([pid, clone["id"]]))) == 2


def test_clone_limits(client, owner, monkeypatch):
    from nemesis.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_clone_generation", 1)
    a = make_agent(client, owner, name="Gen0")
    c1 = client.post(f"{A}/{a['id']}/clone", json={}, headers=owner).json()
    assert client.post(f"{A}/{c1['id']}/clone", json={}, headers=owner).json()["error"]["code"] == "limit_exceeded"
    monkeypatch.setattr(get_settings(), "max_clones_per_agent", 1)
    assert client.post(f"{A}/{a['id']}/clone", json={}, headers=owner).json()["error"]["code"] == "limit_exceeded"


def test_clone_never_copies_unapproved_capabilities():
    from nemesis.capabilities import runtime as caps

    assert all(d.trust_status == "internal_trusted" for d in caps.REGISTRY.values())


# ----------------------------------------------------------------- location


def test_assign_and_migrate_dimension(client, owner):
    w1 = world(client, owner, "Alpha")
    w2 = world(client, owner, "Beta")
    agent = make_agent(client, owner, name="Traveller", home_world_id=w1["id"])
    resp = client.put(f"{A}/{agent['id']}/location", json={"world_id": w2["id"], "reason": "explore"}, headers=owner)
    assert resp.status_code == 200, resp.text
    moved = resp.json()["agent"]
    assert moved["home_world_id"] == w2["id"]
    migs = client.get(f"{A}/{agent['id']}/migrations", headers=owner).json()
    assert migs[0]["from_world_id"] == w1["id"] and migs[0]["to_world_id"] == w2["id"]
    events = client.get("/api/v1/events", params={"agent_id": agent["id"], "event_type": "agent.migrated"},
                        headers=owner).json()["items"]
    assert len(events) == 1
    same = client.put(f"{A}/{agent['id']}/location", json={"world_id": w2["id"]}, headers=owner)
    assert same.json()["error"]["code"] == "no_change"
    dim_agents = client.get(f"/api/v1/dimensions/{moved['dimension_id']}/agents", headers=owner).json()
    assert [a["id"] for a in dim_agents] == [agent["id"]]


# ----------------------------------------------------------------- persistence


def test_agent_data_survives_restart(client, owner):
    agent = make_agent(client, owner, name="Persistent", dna={"research_orientation": 0.8})
    client.post(f"{A}/{agent['id']}/memories", json={"kind": "semantic", "content": "remember me"}, headers=owner)
    reset_engine()
    assert client.get(f"{A}/{agent['id']}", headers=owner).json()["name"] == "Persistent"
    assert client.get(f"{A}/{agent['id']}/dna", headers=owner).json()["traits"]["research_orientation"] == 0.8
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(AgentMemory)) == 2


@pytest.mark.parametrize("bad", ["", "Big Cow!", "x" * 65])
def test_species_validation(client, owner, bad):
    assert client.post(A, json={"name": "x", "species": bad}, headers=owner).status_code == 422
