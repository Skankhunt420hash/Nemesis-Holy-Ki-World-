"""ORION C-63 — Phase 03 (Universal Capability Engine) real demonstration.

Reuses the EXISTING ORION C-63 agent from the Phase 02 demonstration (the one
holding the open ``web.research`` capability request). Nothing is deleted.

Uses only the public HTTP API, a real backend process, a real scheduler worker
process, the real configured language model, real public registries
(GitHub / npm / PyPI) and the real Docker sandbox. Every step's outcome —
including failures and fallbacks — is written to a JSON report.

Required environment (in addition to the normal backend settings from .env):
    NEMESIS_DEMO_USERNAME / NEMESIS_DEMO_PASSWORD  owner account
Optional:
    NEMESIS_DEMO_PROVIDER_TIMEOUT  raise the agent's provider timeout (seconds, max 900) before the demo
    NEMESIS_DEMO_TOOL_NAME  Tool Forge project name (default "csv column statistics")
    NEMESIS_DEMO_AGENT_ID   pick a specific ORION agent (default: the ORION C-63 with an open web.research request)
    NEMESIS_DEMO_PORT       default 8766
    NEMESIS_DEMO_REPORT     default ../docs/demo/orion_c63_phase03_report.json

The script itself enables web research and the sandbox for the backend and
worker processes it starts (NEMESIS_WEB_RESEARCH_ENABLED / NEMESIS_SANDBOX_ENABLED);
the persistent .env defaults stay disabled.

Run from backend/:  python scripts/demo_orion_phase03.py   (or `make demo-orion-phase03`)
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
PY = sys.executable
PORT = int(os.environ.get("NEMESIS_DEMO_PORT", "8766"))
API = f"http://127.0.0.1:{PORT}/api/v1"
REPORT = Path(os.environ.get("NEMESIS_DEMO_REPORT", BACKEND.parent / "docs" / "demo" / "orion_c63_phase03_report.json"))
ENV = {**os.environ, "NEMESIS_WEB_RESEARCH_ENABLED": "true", "NEMESIS_SANDBOX_ENABLED": "true", "PYTHONPATH": str(BACKEND)}

steps: list[dict[str, Any]] = []
token = ""

TOOL_PROJECT = {
    "kind": "tool",
    "name": os.environ.get("NEMESIS_DEMO_TOOL_NAME", "csv column statistics"),
    "objective": ("Given CSV text with a header row, compute for every numeric column the count, mean, min and max. "
                  "Non-numeric cells are ignored; columns without numeric values are omitted."),
    "input_schema": {"type": "object", "properties": {"csv": {"type": "string"}}, "required": ["csv"],
                     "additionalProperties": False},
    "output_schema": {"type": "object", "properties": {"rows": {"type": "integer"}, "columns": {"type": "object"}},
                      "required": ["rows", "columns"]},
    # Test cases are written by the OWNER (this script), never by the model under test.
    "test_cases": [
        {"name": "two numeric rows", "input": {"csv": "a,b\n1,x\n3,y\n"},
         "expected": {"rows": 2, "columns": {"a": {"count": 2, "mean": 2.0, "min": 1, "max": 3}}}},
        {"name": "text column omitted", "input": {"csv": "name\nbob\n"}, "expected": {"rows": 1, "columns": {}}},
        {"name": "two numeric columns", "input": {"csv": "price,hours\n100,2\n300,4\n200,6\n"},
         "expected": {"rows": 3, "columns": {"price": {"count": 3, "mean": 200.0, "min": 100, "max": 300},
                                              "hours": {"count": 3, "mean": 4.0, "min": 2, "max": 6}}}},
    ],
}

# Owner-written fallback (used ONLY if the model cannot produce a passing version; reported as such).
OWNER_FALLBACK = '''
import csv, io, statistics

def run(args):
    rows = list(csv.DictReader(io.StringIO(args["csv"])))
    columns = {}
    for col in (rows[0].keys() if rows else []):
        values = []
        for r in rows:
            try:
                values.append(float(r[col]))
            except (TypeError, ValueError):
                pass
        if values:
            columns[col] = {"count": len(values), "mean": statistics.fmean(values), "min": min(values), "max": max(values)}
    return {"rows": len(rows), "columns": columns}
'''

PYTEST_FILE = '''"""Owner-written pytest suite for the ORION csv statistics utility (runs inside the sandbox)."""
from csv_stats import run


def test_mean_min_max():
    out = run({"csv": "price\\n10\\n20\\n30\\n"})
    assert out["rows"] == 3
    col = out["columns"]["price"]
    assert col["count"] == 3 and abs(col["mean"] - 20.0) < 1e-9 and col["min"] == 10 and col["max"] == 30


def test_non_numeric_ignored():
    out = run({"csv": "name,score\\nann,4\\nbob,x\\n"})
    assert out["rows"] == 2
    assert "name" not in out["columns"]
    assert out["columns"]["score"]["count"] == 1


def test_empty():
    assert run({"csv": "a\\n"}) == {"rows": 0, "columns": {}}
'''


def log(step: str, ok: bool | None, **data: Any) -> None:
    """ok=None marks a step that was BLOCKED by missing infrastructure (not attempted)."""
    entry = {"step": step, "ok": ok, "at": datetime.now(UTC).isoformat(timespec="seconds"), **data}
    steps.append(entry)
    tag = "OK " if ok else ("BLK" if ok is None else "FAIL")
    print(f"[{tag}] {step}: {json.dumps(data, default=str)[:500]}", flush=True)


def call(method: str, path: str, body: Any = None, timeout: float = 900) -> Any:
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
        cwd=BACKEND, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(90):
        try:
            if call("GET", "/system/ready", timeout=2)["status"] == "ready":
                return proc
        except Exception:
            time.sleep(0.5)
    raise SystemExit("backend did not become ready")


def start_worker() -> subprocess.Popen:
    return subprocess.Popen([PY, "-m", "nemesis.worker"], cwd=BACKEND, env=ENV,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(proc: subprocess.Popen) -> None:
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=90)
    except subprocess.TimeoutExpired:
        proc.kill()


def login() -> None:
    global token
    token = call("POST", "/auth/login", {"username": os.environ["NEMESIS_DEMO_USERNAME"],
                                         "password": os.environ["NEMESIS_DEMO_PASSWORD"]})["access_token"]


def wait_job(aid: str, job_id: str, timeout: float = 1800) -> dict[str, Any]:
    end = time.time() + timeout
    while time.time() < end:
        job = next((j for j in call("GET", f"/agents/{aid}/jobs") if j["id"] == job_id), None)
        if job and job["status"] in ("completed", "failed", "cancelled"):
            # The agent returns to idle right after the job finishes.
            for _ in range(30):
                if call("GET", f"/agents/{aid}")["lifecycle_state"] in ("idle", "created"):
                    break
                time.sleep(1)
            return job
        time.sleep(3)
    return {"id": job_id, "status": "timeout"}


def run_capability(aid: str, capability: str, arguments: dict[str, Any], timeout: float = 1800) -> dict[str, Any]:
    """Owner-requested capability run executed by the worker THROUGH the broker (agent permissions apply)."""
    job = call("POST", f"/agents/{aid}/capability-runs", {"capability": capability, "arguments": arguments})
    done = wait_job(aid, job["job_id"], timeout)
    result = dict(done.get("result") or {})
    if result.get("execution_id"):  # the full output lives on the execution record
        execution = call("GET", f"/capability-executions/{result['execution_id']}")
        result["output"] = execution.get("output")
        result.setdefault("error", execution.get("error"))
    return {"job": done, "result": result}


def find_orion() -> str:
    if os.environ.get("NEMESIS_DEMO_AGENT_ID"):
        return os.environ["NEMESIS_DEMO_AGENT_ID"]
    for agent in call("GET", "/agents?q=ORION"):
        if agent["name"] != "ORION C-63":
            continue
        reqs = call("GET", f"/agents/{agent['id']}/capability-requests")
        if any(r["capability_name"] == "web.research" for r in reqs):
            return agent["id"]
    raise SystemExit("No existing ORION C-63 agent with a web.research capability request was found")


def main() -> int:  # noqa: C901, PLR0915 - linear demonstration script
    for var in ("NEMESIS_DEMO_USERNAME", "NEMESIS_DEMO_PASSWORD"):
        if not os.environ.get(var):
            raise SystemExit(f"{var} is required (see module docstring)")
    started = time.time()
    backend = start_backend()
    login()
    call("POST", "/admin/emergency-stop/release")
    aid = find_orion()
    orion = call("GET", f"/agents/{aid}")
    reasoning = call("GET", f"/agents/{aid}/reasoning")
    log("0. reuse existing ORION C-63 (no records deleted)", reasoning["can_reason"], agent_id=aid,
        created_at=orion["created_at"], model=reasoning.get("model"), cycles_completed=orion["cycles_completed"])
    if not reasoning["can_reason"]:
        log("live demonstration", False, blocked=reasoning.get("reason"))
        return finish(backend, started)
    if os.environ.get("NEMESIS_DEMO_PROVIDER_TIMEOUT") and orion.get("provider_id"):
        # Owner configuration change (audited): CPU models need longer than 300 s for 4k-token code generations.
        prov = call("PATCH", f"/providers/{orion['provider_id']}",
                    {"timeout_seconds": float(os.environ["NEMESIS_DEMO_PROVIDER_TIMEOUT"])})
        log("0b. provider timeout raised by the owner", True, provider=prov["name"], timeout_seconds=prov["timeout_seconds"])
    if orion["performance_mode"] != "normal":
        call("PATCH", f"/agents/{aid}", {"performance_mode": "normal"})

    # 1. existing missing capability request ------------------------------------------------
    req = next(r for r in call("GET", f"/agents/{aid}/capability-requests") if r["capability_name"] == "web.research")
    acq = call("POST", "/acquisitions", {"capability_name": "web.research", "capability_request_id": req["id"]})
    log("1. retrieve existing web.research capability request", True, request_id=req["id"], status=req["status"],
        justification=req["justification"][:200], acquisition_project=acq["id"], acquisition_status=acq["status"])

    # 2. real web research capability available ------------------------------------------------
    status = call("GET", "/system/capability-engine")
    web = call("GET", "/capabilities/web.research")
    log("2. real web research capability available", web["availability"] == "active" and status["web_research"]["enabled"],
        availability=web["availability"], providers=status["web_research"]["providers"],
        sandbox=status["sandbox"].get("ok"), sandbox_image=status["sandbox"].get("image"))

    # 3. assign the authorized capability (developer autonomy policy) ------------------------
    developer = next(p for p in call("GET", "/autonomy-policies")["policies"] if p["profile"] == "developer" and p["is_builtin"])
    call("PUT", f"/agents/{aid}/autonomy-policy", {"policy_id": developer["id"]})
    cstat = {c["id"]: c["status"] for c in call("GET", f"/agents/{aid}/capability-status")}
    log("3. capability authorized via the developer autonomy policy", cstat.get("web.research") == "usable",
        policy=developer["name"], web_research=cstat.get("web.research"), sandbox_code=cstat.get("code.run_tests"),
        restricted_still_gated=cstat.get("openhands.submit_task"))

    worker = start_worker()
    try:
        # 4-7. real public research -----------------------------------------------------------
        t0 = time.time()
        research = call("POST", f"/agents/{aid}/research", {"objective": (
            "Research AI photography services (AI headshots, product photography, photo editing) and the open-source "
            "image-generation technologies that could power such a studio.")})
        job = wait_job(aid, research["job_id"], 1800)
        task = call("GET", f"/research/{research['research_task_id']}")
        log("4. real public research executed by the worker", task["status"] == "completed", job_status=job["status"],
            research_status=task["status"], error=task.get("error"), wall_seconds=round(time.time() - t0, 1),
            sources=len(task.get("sources") or []), stats=task["stats"],
            steps=[(s["step"], s["name"], s["model_directed"]) for s in task.get("steps") or []])
        log("5. cited research report", bool(task.get("sources")) and bool(task.get("summary")),
            summary=task.get("summary", "")[:600],
            findings=[{"statement": f["statement"][:220], "sources": f["source_ids"]} for f in task["findings"][:6]],
            conflicts=len(task["conflicts"]),
            source_urls=[s["url"] for s in (task.get("sources") or [])[:12]])
        report = call("GET", f"/artifacts/{task['report_artifact_id']}") if task.get("report_artifact_id") else None
        log("6. report stored as artifact", report is not None, artifact_id=report and report["id"],
            name=report and report["name"], bytes=report and report["size_bytes"], sha256=report and report["sha256"])
        mems = call("GET", f"/agents/{aid}/memories?limit=200")
        research_mems = [m for m in mems if (m.get("source") or "").startswith("research") or "research" in json.dumps(m.get("metadata", {}))]
        log("7. research memories saved", bool(research_mems), research_memories=len(research_mems), total_memories=len(mems),
            sample=[m["content"][:160] for m in research_mems[:3]])
        if task["status"] == "completed":
            call("PATCH", f"/agents/{aid}/capability-requests/{req['id']}", {"status": "fulfilled"})

        # 8-9. image-generation technology + integration proposal -----------------------------
        img = call("POST", "/acquisitions", {"capability_name": "image generation", "lead_agent_id": aid,
                                             "description": "Generate photographic images locally for an AI photography studio."})
        t0 = time.time()
        if img["status"] == "proposal_ready" and img.get("proposal"):
            hjob = {"status": "reused proposal from an earlier run of this demo", "result": None}
        else:
            hunt = call("POST", f"/acquisitions/{img['id']}/hunt", {"agent_id": aid})
            hjob = wait_job(aid, hunt["job_id"], 1800)
        img = call("GET", f"/acquisitions/{img['id']}")
        proposal = img.get("proposal") or {}
        cands = proposal.get("candidates") or []
        log("8. image-generation technology identified (Technology Hunter)", bool(cands) and img["status"] == "proposal_ready",
            job_status=hjob["status"], job_result=hjob.get("result"), status=img["status"], selected=img.get("selected_technology"),
            candidates=[f"{c['provider']}:{c['name']}" for c in cands[:10]], wall_seconds=round(time.time() - t0, 1))
        log("9. structured integration proposal", bool(proposal.get("proposal")), model_directed=proposal.get("model_directed"),
            proposal=proposal.get("proposal"), artifact_id=img.get("proposal_artifact_id"))

        # 10. isolated development workspace ----------------------------------------------------
        existing = [w for w in call("GET", f"/agents/{aid}/workspaces") if w["slug"] == "orion-tools"]
        ws = existing[0] if existing else call("POST", f"/agents/{aid}/workspaces", {"name": "orion-tools"})
        log("10. isolated development workspace", ws["status"] == "active", workspace=ws["slug"], quota=ws["quota_bytes"])

        # 11. develop a small useful utility (Tool Forge, the agent's own model) ------------------
        projects = [p for p in call("GET", "/forge/projects") if p["name"] == TOOL_PROJECT["name"]]
        project = projects[0] if projects else call("POST", "/forge/projects", {**TOOL_PROJECT, "agent_id": aid})
        if project["status"] != "registered":
            t0 = time.time()
            dev = call("POST", f"/forge/projects/{project['id']}/develop")
            djob = wait_job(aid, dev["job_id"], 4000)
            project = call("GET", f"/forge/projects/{project['id']}")
            versions = project.get("versions") or []
            model_passed = [v for v in versions if v["status"] == "passed" and v["generation_method"] != "owner"]
            log("11. utility developed by ORION's model in the Tool Forge", bool(model_passed), job_status=djob["status"],
                job_result=djob.get("result"), wall_seconds=round(time.time() - t0, 1),
                versions=[{"v": v["version"], "method": v["generation_method"], "by": v["generated_by"], "status": v["status"],
                           "tests": f"{v['test_report'].get('passed')}/{v['test_report'].get('total')}",
                           "static_issues": v["static_check"]["issues"]} for v in versions])
            if not model_passed:
                v = call("POST", f"/forge/projects/{project['id']}/versions",
                         {"source_code": OWNER_FALLBACK, "notes": "OWNER fallback after the model did not pass the tests"})
                call("POST", f"/forge/projects/{project['id']}/versions/{v['version']}/test")
                log("11b. owner-written fallback version (NOT agent work)", True, version=v["version"])
            project = call("GET", f"/forge/projects/{project['id']}")
        active = next((v for v in project.get("versions") or [] if v["version"] == project["active_version"]), None)

        # 12. genuine tests: forge harness in the sandbox + pytest in the workspace ----------------
        log("12a. forge test cases executed in the sandbox", bool(active and active["status"] == "passed"),
            version=active and active["version"], method=active and active["generation_method"],
            report=active and {k: active["test_report"].get(k) for k in ("passed", "total")},
            cases=active and [(c["name"], c["passed"]) for c in active["test_report"].get("cases", [])])
        if active:
            call("PUT", f"/agents/{aid}/workspaces/{ws['id']}/file", {"path": "csv_stats/csv_stats.py", "content": active["source_code"]})
            call("PUT", f"/agents/{aid}/workspaces/{ws['id']}/file", {"path": "csv_stats/test_csv_stats.py", "content": PYTEST_FILE})
            tests = run_capability(aid, "code.run_tests", {"workspace": ws["slug"], "framework": "pytest", "cwd": "csv_stats"})
            out = (tests["result"].get("output") or {})
            log("12b. pytest suite executed in the isolated sandbox", bool(tests["result"].get("ok"))
                and out.get("tests_passed") is True, job_status=tests["job"]["status"],
                summary=out.get("summary"), exit_code=out.get("exit_code"), error=tests["result"].get("error"),
                stdout_tail=str(out.get("stdout", ""))[-600:])

        # 13. register the validated utility -----------------------------------------------------
        if project["status"] != "registered" and active:
            reg = call("POST", f"/forge/projects/{project['id']}/register", {})
        else:
            reg = {"capability": project.get("capability_key")}
        cap = call("GET", f"/capabilities/{reg['capability']}") if reg.get("capability") else None
        log("13. validated utility registered as a capability", bool(cap) and cap["availability"] == "active",
            capability=reg.get("capability"), source=cap and cap["source"], trust=cap and cap["trust_status"],
            provenance=cap and cap["provenance"])

        # 14. use it to produce a real output -----------------------------------------------------
        if cap:
            call("POST", f"/agents/{aid}/capabilities/{cap['id']}/grant")
            rows = ["candidate,stars,description_chars"]
            for i, c in enumerate(cands):
                stars = c.get("stars")
                rows.append(f"{i + 1},{'' if stars is None else stars},{len(c.get('description') or '')}")
            csv_text = "\n".join(rows) + "\n"
            used = run_capability(aid, cap["id"], {"csv": csv_text})
            output = used["result"].get("output")
            stored = None
            if used["result"].get("ok"):
                stored = run_capability(aid, "artifact.store_text", {
                    "name": "image-generation-candidates-statistics.json", "kind": "data",
                    "content": json.dumps({"input_csv": csv_text, "statistics": output,
                                           "source": f"Technology Hunter candidates of acquisition {img['id']}"}, indent=2)})
            log("14. registered utility produced a real output", bool(used["result"].get("ok")), job_status=used["job"]["status"],
                input_rows=len(rows) - 1, output=output, error=used["result"].get("error"),
                artifact=stored and (stored["result"].get("output") or {}).get("artifact_id"))
    finally:
        stop(worker)

    # 15. persistence + restart recovery ------------------------------------------------------
    def snapshot() -> dict[str, Any]:
        return {"research": len(call("GET", f"/research?agent_id={aid}")),
                "artifacts": call("GET", f"/artifacts?agent_id={aid}")["total"],
                "memories": len(call("GET", f"/agents/{aid}/memories?limit=500")),
                "workspace_files": len(call("GET", f"/agents/{aid}/workspaces/{ws['id']}/files")["files"]),
                "forge_status": call("GET", f"/forge/projects/{project['id']}")["status"],
                "acquisitions": sorted(a["status"] for a in call("GET", "/acquisitions")),
                "policy": (call("GET", f"/agents/{aid}/autonomy-policy")["policy"] or {}).get("name")}

    before = snapshot()
    stop(backend)
    backend = start_backend()
    login()
    after = snapshot()
    log("15. results persisted; state survives backend restart", before == after, before=before, after=after)

    # 16-19. multimedia (conditional) --------------------------------------------------------
    comfy = next((i for i in call("GET", "/system/capability-engine")["integrations"] if i["kind"] == "comfyui"), {})
    if comfy.get("verification_status") == "live_verified":
        log("16-19. multimedia", False, note="ComfyUI is live verified but this script does not drive it automatically")
    else:
        for n, what in ((16, "configure the multimedia adapter"), (17, "submit a real image-generation task"),
                        (18, "retrieve the generated image"), (19, "register the image as an artifact")):
            log(f"{n}. {what}", None, blocked="No ComfyUI (or other image backend) is reachable: no GPU and model "
                "downloads (huggingface.co) are blocked in this environment. Nothing was generated.",
                comfyui_status=comfy.get("verification_status", "not_configured"))
    return finish(backend, started)


def finish(backend: subprocess.Popen, started: float) -> int:
    stop(backend)
    required = [s for s in steps if s["ok"] is not None]
    ok = all(s["ok"] for s in required)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps({
        "demo": "ORION C-63 — Phase 03 Universal Capability Engine",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "all_attempted_steps_ok": ok, "blocked_steps": [s["step"] for s in steps if s["ok"] is None],
        "duration_seconds": round(time.time() - started, 1), "steps": steps}, indent=2, default=str))
    print(f"\nReport written to {REPORT} — all attempted steps ok: {ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
