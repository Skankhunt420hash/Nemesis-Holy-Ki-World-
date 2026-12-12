"""ORION C-63 — real end-to-end Genesis Engine demonstration.

Uses ONLY the public HTTP API, a real backend process, real scheduler worker
processes and a REAL language model. Nothing is mocked. The script records
what actually happened (including failures) to a JSON report.

Requirements (environment):
    NEMESIS_DATABASE_URL / NEMESIS_SECRET_KEY   (the normal backend settings, e.g. from .env)
    NEMESIS_DEMO_USERNAME, NEMESIS_DEMO_PASSWORD (an owner/admin account)
    NEMESIS_DEMO_LLM_URL        e.g. http://127.0.0.1:8081/v1  (OpenAI-compatible) or http://127.0.0.1:11434 (Ollama)
    NEMESIS_DEMO_LLM_MODEL      e.g. qwen3-1.7b
    NEMESIS_DEMO_LLM_KIND       openai_compatible (default) | ollama
    NEMESIS_DEMO_LLM_STRUCTURED json_schema (default) | json_object_schema | prompt_only
Optional:
    NEMESIS_DEMO_PORT (default 8765), NEMESIS_DEMO_REPORT (default ../docs/demo/orion_c63_report.json)

Run from backend/:  python scripts/demo_orion.py   (or `make demo-orion` from the repo root)
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
PY = sys.executable
PORT = int(os.environ.get("NEMESIS_DEMO_PORT", "8765"))
API = f"http://127.0.0.1:{PORT}/api/v1"
REPORT = Path(os.environ.get("NEMESIS_DEMO_REPORT", BACKEND.parent / "docs" / "demo" / "orion_c63_report.json"))

steps: list[dict[str, Any]] = []
token = ""


def log(step: str, ok: bool, **data: Any) -> None:
    entry = {"step": step, "ok": ok, "at": datetime.now(UTC).isoformat(timespec="seconds"), **data}
    steps.append(entry)
    print(f"[{'OK ' if ok else 'FAIL'}] {step}: {json.dumps(data, default=str)[:400]}", flush=True)


def call(method: str, path: str, body: Any = None, timeout: float = 600) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read() or b"{}")
        raise RuntimeError(f"{method} {path} -> {exc.code}: {payload.get('error', payload)}") from None


def start_backend() -> subprocess.Popen:
    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "--factory", "nemesis.main:create_app", "--port", str(PORT), "--log-level", "warning"],
        cwd=BACKEND, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            if call("GET", "/system/ready", timeout=2)["status"] == "ready":
                return proc
        except Exception:
            time.sleep(0.5)
    raise SystemExit("backend did not become ready")


def stop(proc: subprocess.Popen) -> None:
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()


def worker_once() -> str:
    """One scheduler tick in a separate process; waits for started cycles."""
    out = subprocess.run([PY, "-m", "nemesis.worker", "--once"], cwd=BACKEND, capture_output=True, text=True, timeout=1800)
    return out.stdout.strip().splitlines()[-1] if out.stdout.strip() else out.stderr[-300:]


def wait_for(pred, timeout: float = 600, interval: float = 1.0) -> Any:
    end = time.time() + timeout
    while time.time() < end:
        value = pred()
        if value:
            return value
        time.sleep(interval)
    return None


def latest_cycle(aid: str) -> dict[str, Any] | None:
    cycles = call("GET", f"/agents/{aid}/cycles")
    return call("GET", f"/agents/{aid}/cycles/{cycles[0]['id']}") if cycles else None


def main() -> int:  # noqa: C901 - linear demo script
    global token
    for var in ("NEMESIS_DEMO_USERNAME", "NEMESIS_DEMO_PASSWORD", "NEMESIS_DEMO_LLM_URL", "NEMESIS_DEMO_LLM_MODEL"):
        if not os.environ.get(var):
            raise SystemExit(f"{var} is required (see module docstring)")
    started = time.time()
    backend = start_backend()
    token = call("POST", "/auth/login", {"username": os.environ["NEMESIS_DEMO_USERNAME"],
                                          "password": os.environ["NEMESIS_DEMO_PASSWORD"]})["access_token"]
    # Clean slate for the safety switches (a previous demo run may have left the emergency stop on).
    call("POST", "/admin/emergency-stop/release")

    # --- AI provider (real model) -------------------------------------------------
    llm_url, model = os.environ["NEMESIS_DEMO_LLM_URL"], os.environ["NEMESIS_DEMO_LLM_MODEL"]
    existing = [p for p in call("GET", "/providers") if p["base_url"] == llm_url]
    provider = existing[0] if existing else call("POST", "/providers", {
        "name": f"demo-local-{int(time.time())}", "kind": os.environ.get("NEMESIS_DEMO_LLM_KIND", "openai_compatible"),
        "base_url": llm_url, "default_model": model, "timeout_seconds": 300, "max_retries": 1,
        "structured_output": os.environ.get("NEMESIS_DEMO_LLM_STRUCTURED", "json_schema")})
    test = call("POST", f"/providers/{provider['id']}/test", {"model": model})
    log("provider connection test (real model)", test.get("completion_ok", False), model=test.get("model"),
        sample=test.get("sample"), latency_ms=test.get("latency_ms"), error=test.get("error"))
    if not test.get("completion_ok"):
        log("live AI demonstration", False, blocked="no working real model provider")
        return finish(backend, started)

    # --- 1-4: create ORION, world, DNA, provider ----------------------------------
    worlds = call("GET", "/worlds")
    world = next((w for w in worlds if w["slug"] == "genesis-c-63"), None) or call(
        "POST", "/worlds", {"name": f"ORION Demo World {int(time.time())}"})
    orion = call("POST", "/agents", {
        "name": "ORION C-63", "species": "human", "home_world_id": world["id"], "specialization": "entrepreneur",
        "potential_specializations": ["AI photography", "marketing", "product strategy"],
        "identity": {"biography": "A newly created entrepreneurial agent in the NEMESIS laboratory.",
                     "communication_style": "concise and practical", "interests": ["photography", "AI", "business"],
                     "motivations": ["build a sustainable company", "learn quickly"]},
        "dna": {"curiosity": 0.85, "creativity": 0.8, "analytical_orientation": 0.7, "research_orientation": 0.75,
                "entrepreneurial_orientation": 0.95, "leadership_orientation": 0.7,
                "professional_interests": ["AI photography", "creative services"],
                "long_term_ambitions": ["found an AI photography company"]},
        "provider_id": provider["id"], "model_name": model, "performance_mode": "normal",
    })
    aid = orion["id"]
    log("1. create ORION C-63", True, agent_id=aid, name=orion["name"])
    log("2. assign world/dimension", orion["home_world_id"] == world["id"] and orion["dimension_id"] is not None,
        world=world["name"], dimension_id=orion["dimension_id"])
    dna = call("GET", f"/agents/{aid}/dna")
    log("3. Digital DNA set", dna["traits"]["entrepreneurial_orientation"] == 0.95, version=dna["version"])
    reasoning = call("GET", f"/agents/{aid}/reasoning")
    log("4. AI provider assigned", reasoning["can_reason"], provider=reasoning.get("provider"), model=reasoning.get("model"))

    # --- 5: objective -----------------------------------------------------------
    goal = call("POST", f"/agents/{aid}/goals", {
        "title": "Investigate how I could establish an AI photography company", "category": "business_development",
        "priority": 9, "description": "Identify the market, the services, the steps, and which capabilities I lack.",
        "success_criteria": "A concrete plan and a list of missing capabilities"})
    log("5. objective assigned", goal["status"] == "active", goal_id=goal["id"])

    # --- 6-9: cognitive cycles ----------------------------------------------------
    for label, mode in (("cycle 1 (normal mode)", "normal"), ("cycle 2 (evolution mode)", "evolution")):
        call("PATCH", f"/agents/{aid}", {"performance_mode": mode})
        call("POST", f"/agents/{aid}/cycles", {"goal_id": goal["id"]})
        t0 = time.time()
        tick = worker_once()
        cycle = latest_cycle(aid)
        log(f"6. {label} executed by worker process", cycle is not None and cycle["status"] == "completed",
            worker=tick, status=cycle and cycle["status"], error=cycle and cycle["error"],
            wall_seconds=round(time.time() - t0, 1), model_calls=cycle and cycle["model_calls"],
            tokens=cycle and cycle["input_tokens"] + cycle["output_tokens"])
        if cycle and cycle.get("decision"):
            log(f"7. plan produced ({label})", True, objective=cycle["decision"]["plan"]["objective"],
                steps=[s["description"] for s in cycle["decision"]["plan"]["steps"]],
                operations=[(o["capability"], o["ok"], o["error_code"]) for o in cycle["operations"]])
        if cycle and cycle.get("evaluation"):
            log(f"9. self-evaluation ({label})", True, outcome=cycle["evaluation"]["outcome"],
                summary=cycle["evaluation"]["summary"], lessons=cycle["evaluation"].get("lessons"),
                system_findings=[f["description"] for f in cycle["evaluation"].get("system_findings", [])])

    requests = call("GET", f"/agents/{aid}/capability-requests")
    log("7b. missing capabilities identified & persisted", bool(requests),
        capability_requests=[r["capability_name"] for r in requests])
    memories = call("GET", f"/agents/{aid}/memories?limit=200")
    by_kind: dict[str, int] = {}
    for m in memories:
        by_kind[m["kind"]] = by_kind.get(m["kind"], 0) + 1
    log("8. memories persisted", len(memories) > 1, count=len(memories), by_kind=by_kind,
        trust={t: sum(1 for m in memories if m["trust"] == t) for t in {m["trust"] for m in memories}})
    proposals = call("GET", f"/agents/{aid}/improvement-proposals")
    log("9b. improvement proposals", True, count=len(proposals),
        proposals=[{"type": p["limitation_type"], "improvement": p["proposed_improvement"]} for p in proposals])

    # --- 10: restart ---------------------------------------------------------------
    snapshot = {"memories": len(memories), "requests": len(requests),
                "cycles": len(call("GET", f"/agents/{aid}/cycles")), "dna_version": dna["version"]}
    stop(backend)
    backend = start_backend()
    token = call("POST", "/auth/login", {"username": os.environ["NEMESIS_DEMO_USERNAME"],
                                          "password": os.environ["NEMESIS_DEMO_PASSWORD"]})["access_token"]
    after = {"memories": len(call("GET", f"/agents/{aid}/memories?limit=200")),
             "requests": len(call("GET", f"/agents/{aid}/capability-requests")),
             "cycles": len(call("GET", f"/agents/{aid}/cycles")), "dna_version": call("GET", f"/agents/{aid}/dna")["version"]}
    log("10. state survives backend restart", after == snapshot, before=snapshot, after=after)

    # --- 11-12: clone --------------------------------------------------------------
    clone = call("POST", f"/agents/{aid}/clone", {"name": "ORION C-63 II", "memory_kinds": ["semantic", "procedural", "goal"],
                                                   "include_goals": True})
    clone_dna = call("GET", f"/agents/{clone['id']}/dna")["traits"]
    clone_mems = call("GET", f"/agents/{clone['id']}/memories?limit=200")
    log("11. clone with DNA and memories", clone_dna["entrepreneurial_orientation"] == 0.95 and len(clone_mems) > 1,
        clone_id=clone["id"], inherited_memories=len(clone_mems))
    call("PATCH", f"/agents/{clone['id']}", {"identity": {"biography": "I am the clone, with my own path."}})
    parent_now = call("GET", f"/agents/{aid}")
    independent = (clone["id"] != aid and clone["parent_agent_id"] == aid and clone["generation"] == 1
                   and parent_now["identity"]["biography"] != "I am the clone, with my own path."
                   and call("GET", f"/agents/{clone['id']}/budget")["used_model_calls"] == 0)
    log("12. clone has an independent identity", independent, generation=clone["generation"],
        autonomy_enabled=clone["autonomy_enabled"])

    # --- 13: pause & resume ---------------------------------------------------------
    call("POST", f"/agents/{aid}/cycles", {"goal_id": goal["id"]})
    paused = call("POST", f"/agents/{aid}/pause")
    job = call("GET", f"/agents/{aid}/jobs")[0]
    resumed = call("POST", f"/agents/{aid}/resume")
    log("13a. pause cancels queued work; resume", paused["lifecycle_state"] == "paused" and job["status"] == "cancelled"
        and resumed["lifecycle_state"] == "idle", job_status=job["status"])

    worker = subprocess.Popen([PY, "-m", "nemesis.worker"], cwd=BACKEND, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        call("POST", f"/agents/{aid}/cycles", {"goal_id": goal["id"]})
        thinking = wait_for(lambda: call("GET", f"/agents/{aid}")["lifecycle_state"] in ("thinking", "executing"), 120)
        call("POST", f"/agents/{aid}/pause")
        done = wait_for(lambda: (c := call("GET", f"/agents/{aid}/cycles")[0])["status"] != "running" and c, 900, 2)
        log("13b. pause during a running cycle cancels it", bool(thinking) and bool(done) and done["status"] == "cancelled",
            cycle_status=done and done["status"], reason=done and done["error"])
        call("POST", f"/agents/{aid}/resume")

        # --- 14: emergency cancellation -------------------------------------------------
        call("POST", f"/agents/{aid}/cycles", {"goal_id": goal["id"]})
        thinking = wait_for(lambda: call("GET", f"/agents/{aid}")["lifecycle_state"] in ("thinking", "executing"), 120)
        stop_result = call("POST", "/admin/emergency-stop", {"reason": "ORION demo emergency cancellation"})
        done = wait_for(lambda: (c := call("GET", f"/agents/{aid}/cycles")[0])["status"] != "running" and c, 900, 2)
        blocked = None
        try:
            call("POST", f"/agents/{aid}/resume")
            call("POST", f"/agents/{aid}/cycles")
        except RuntimeError as exc:
            blocked = str(exc)
        log("14. emergency stop cancels the running cycle and blocks new work",
            bool(thinking) and bool(done) and done["status"] == "cancelled" and blocked is not None
            and "emergency_stop_active" in blocked,
            cancelled_jobs=stop_result["cancelled_jobs"], cycle_status=done and done["status"], new_work=blocked)
        call("POST", "/admin/emergency-stop/release")
    finally:
        stop(worker)

    return finish(backend, started)


def finish(backend: subprocess.Popen, started: float) -> int:
    stop(backend)
    ok = all(s["ok"] for s in steps)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps({"demo": "ORION C-63", "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                                  "model": os.environ.get("NEMESIS_DEMO_LLM_MODEL"), "all_steps_ok": ok,
                                  "duration_seconds": round(time.time() - started, 1), "steps": steps}, indent=2))
    print(f"\nReport written to {REPORT} — all steps ok: {ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
