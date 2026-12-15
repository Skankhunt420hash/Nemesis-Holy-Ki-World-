"""Tool Forge and Autonomous Connector Builder.

Pipeline for a project (every step is recorded in ``history`` with
``model_directed`` true/false so nobody mistakes deterministic plumbing for
agent intelligence):

  create project (owner or agent) → implementation (model-generated, or
  owner-provided) → static check → sandbox tests against the project's test
  cases (written by the owner/system, NOT by the model that wrote the code) →
  bounded repair loop (model) → validated version → registration as a
  ``tool.<slug>`` / ``connector.<slug>`` capability → optional rollback,
  disable and export.

Tool contract: ``run(args: dict) -> dict``.
Connector contract: ``build_request(args) -> {"method": "GET", "path": str,
"params": dict}`` and ``parse(status: int, body) -> dict``; the HTTP request
itself is performed by NEMESIS (host side, read-only GET, owner-configured
base URL) and only parsing runs in the sandbox.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import time
import uuid
import zipfile
from typing import Any

import jsonschema
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.core.config import get_settings
from nemesis.core.database import session_scope
from nemesis.core.errors import AppError, ConflictError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.enums import CapabilityAvailability, ForgeKind, ForgeStatus, ModelTaskKind
from nemesis.domain.models import Agent, CapabilityDefinitionRecord, ForgeProject, ForgeVersion
from nemesis.events.service import record_event
from nemesis.forge import checks
from nemesis.sandbox import docker

SLUG_RE = re.compile(r"[^a-z0-9_]+")
ENTRIES = {ForgeKind.TOOL.value: ("run",), ForgeKind.CONNECTOR.value: ("build_request", "parse")}


def slugify(name: str) -> str:
    slug = SLUG_RE.sub("_", name.lower()).strip("_")[:48]
    if not slug or not slug[0].isalpha():
        slug = f"t_{slug}"[:48]
    return slug


def capability_key(project: ForgeProject) -> str:
    return f"{'tool' if project.kind == ForgeKind.TOOL.value else 'connector'}.{project.slug}"


def _history(project: ForgeProject, step: str, model_directed: bool, **detail: Any) -> None:
    project.history = [*(project.history or []), {"at": utcnow().isoformat(), "step": step,
                                          "model_directed": model_directed, **detail}][-200:]


def _validate_schema(schema: dict[str, Any], what: str) -> None:
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
    except jsonschema.SchemaError as exc:
        raise AppError(f"Invalid {what} JSON schema: {exc.message}"[:300], code="invalid_schema") from exc
    if schema.get("type") != "object":
        raise AppError(f"{what} schema must describe an object", code="invalid_schema")


def _validate_cases(kind: str, cases: list[dict[str, Any]], input_schema: dict[str, Any]) -> None:
    if not 1 <= len(cases) <= 30:
        raise AppError("Provide between 1 and 30 test cases", code="invalid_test_cases")
    for i, c in enumerate(cases):
        if not isinstance(c, dict):
            raise AppError(f"test case {i} must be an object", code="invalid_test_cases")
        if kind == ForgeKind.TOOL.value:
            if "input" not in c or ("expected" not in c and not c.get("expect_error")):
                raise AppError(f"test case {i} needs 'input' and 'expected' (or expect_error)", code="invalid_test_cases")
            if not c.get("expect_error"):
                try:
                    jsonschema.validate(c["input"], input_schema)
                except jsonschema.ValidationError as exc:
                    raise AppError(f"test case {i} input violates the input schema: {exc.message}"[:300],
                                   code="invalid_test_cases") from exc
        else:
            if "request_input" in c:
                if "expected_request" not in c:
                    raise AppError(f"test case {i} needs expected_request", code="invalid_test_cases")
            elif "response" in c:
                if "expected" not in c:
                    raise AppError(f"test case {i} needs expected", code="invalid_test_cases")
            else:
                raise AppError(f"connector test case {i} needs request_input or response", code="invalid_test_cases")


def create_project(session: Session, *, kind: str, name: str, objective: str, input_schema: dict[str, Any],
                   output_schema: dict[str, Any], test_cases: list[dict[str, Any]], spec: dict[str, Any] | None = None,
                   agent_id: uuid.UUID | None = None, actor_user_id: uuid.UUID | None = None,
                   test_cases_author: str = "owner", acquisition_project_id: uuid.UUID | None = None) -> ForgeProject:
    kind = ForgeKind(kind).value
    _validate_schema(input_schema, "input")
    _validate_schema(output_schema, "output")
    _validate_cases(kind, test_cases, input_schema)
    spec = dict(spec or {})
    if kind == ForgeKind.CONNECTOR.value:
        from nemesis.integrations.http import validate_base_url

        if not spec.get("base_url"):
            raise AppError("Connector spec needs base_url", code="invalid_spec")
        spec["base_url"] = validate_base_url(spec["base_url"])
        env = spec.get("api_key_env")
        if env:
            from nemesis.integrations.http import API_KEY_ENV_PATTERN

            if not API_KEY_ENV_PATTERN.match(env):
                raise AppError("api_key_env must look like NEMESIS_INTEGRATION_<NAME>_KEY", code="invalid_spec")
    if agent_id is not None and session.get(Agent, agent_id) is None:
        raise NotFoundError("Agent not found")
    slug = slugify(name)
    if session.scalar(select(ForgeProject.id).where(ForgeProject.slug == slug)):
        raise ConflictError(f"A forge project named '{slug}' already exists", code="forge_duplicate")
    open_count = session.scalar(select(func.count()).select_from(ForgeProject).where(
        ForgeProject.status.in_([ForgeStatus.DRAFT.value, ForgeStatus.DEVELOPING.value, ForgeStatus.TESTING.value]))) or 0
    if open_count >= 50:
        raise AppError("Too many open forge projects", code="forge_limit")
    p = ForgeProject(kind=kind, slug=slug, name=name[:160], objective=objective[:4000], agent_id=agent_id,
                     created_by_user_id=actor_user_id, input_schema=input_schema, output_schema=output_schema,
                     test_cases=test_cases, test_cases_author=test_cases_author, spec=spec,
                     acquisition_project_id=acquisition_project_id)
    _history(p, "created", False, by="owner" if actor_user_id else "agent", test_cases=len(test_cases),
             test_cases_author=test_cases_author)
    session.add(p)
    session.flush()
    audit(session, action="forge.project_create", actor_user_id=actor_user_id,
          actor_type="user" if actor_user_id else "agent", target_type="forge_project", target_id=p.id,
          details={"kind": kind, "slug": slug, "agent_id": str(agent_id) if agent_id else None})
    record_event(session, "forge.project_created", agent_id=agent_id, actor_user_id=actor_user_id,
                 payload={"project_id": str(p.id), "slug": slug, "kind": kind})
    return p


def get_project(session: Session, project_id: uuid.UUID) -> ForgeProject:
    p = session.get(ForgeProject, project_id)
    if p is None:
        raise NotFoundError("Forge project not found")
    return p


def list_projects(session: Session, agent_id: uuid.UUID | None = None) -> list[ForgeProject]:
    stmt = select(ForgeProject).order_by(ForgeProject.created_at.desc()).limit(200)
    if agent_id is not None:
        stmt = stmt.where(ForgeProject.agent_id == agent_id)
    return list(session.scalars(stmt))


def versions(session: Session, project_id: uuid.UUID) -> list[ForgeVersion]:
    return list(session.scalars(select(ForgeVersion).where(ForgeVersion.project_id == project_id)
                                .order_by(ForgeVersion.version)))


def get_version(session: Session, project_id: uuid.UUID, version: int) -> ForgeVersion:
    v = session.scalar(select(ForgeVersion).where(ForgeVersion.project_id == project_id, ForgeVersion.version == version))
    if v is None:
        raise NotFoundError("Forge version not found")
    return v


def add_version(session: Session, project: ForgeProject, source: str, *, method: str, generated_by: str,
                notes: str = "", actor_user_id: uuid.UUID | None = None) -> ForgeVersion:
    if project.status in (ForgeStatus.REGISTERED.value,) and method != "owner":
        pass  # new versions may be developed while an older one stays registered
    number = (session.scalar(select(func.max(ForgeVersion.version)).where(ForgeVersion.project_id == project.id)) or 0) + 1
    static = checks.static_check(source, ENTRIES[project.kind])
    v = ForgeVersion(project_id=project.id, version=number, source_code=source, generation_method=method,
                     generated_by=generated_by[:200], static_check=static,
                     status="untested" if static["ok"] else "rejected",
                     sha256=hashlib.sha256(source.encode()).hexdigest(), notes=notes[:4000])
    session.add(v)
    if project.status == ForgeStatus.DRAFT.value:
        project.status = ForgeStatus.DEVELOPING.value
    _history(project, "version_added", method.startswith("model"), version=number, method=method,
             generated_by=generated_by[:120], static_ok=static["ok"], issues=static["issues"][:5])
    session.flush()
    audit(session, action="forge.version_add", actor_user_id=actor_user_id,
          actor_type="user" if actor_user_id else "agent", target_type="forge_project", target_id=project.id,
          details={"version": number, "method": method, "sha256": v.sha256, "static_ok": static["ok"]})
    record_event(session, "forge.version_added", agent_id=project.agent_id, actor_user_id=actor_user_id,
                 payload={"project_id": str(project.id), "version": number, "method": method, "static_ok": static["ok"]})
    return v


# ----------------------------------------------------------------- sandbox execution


def run_in_sandbox(source: str, calls: list[dict[str, Any]], *, timeout: float | None = None,
                   cancel: Any = None) -> dict[str, Any]:
    """Execute calls against ``source`` in ONE fresh sandbox container (no workspace)."""
    stdin, nonce = checks.harness_spec(source, calls)
    t = timeout or min(60, get_settings().sandbox_max_timeout_seconds)
    result = docker.run(None, ["python", "-I", "-c", checks.HARNESS], timeout=t, stdin=stdin, cancel=cancel,
                        max_output=400_000)
    parsed = checks.parse_harness_output(result.stdout, nonce)
    return {"sandbox": {k: v for k, v in result.as_dict().items() if k not in ("stdout",)},
            "parsed": parsed, "container": result.container}


def _calls_for_cases(kind: str, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    calls = []
    for c in cases:
        if kind == ForgeKind.TOOL.value:
            calls.append({"fn": "run", "args": [c["input"]]})
        elif "request_input" in c:
            calls.append({"fn": "build_request", "args": [c["request_input"]]})
        else:
            calls.append({"fn": "parse", "args": [c["response"].get("status", 200), c["response"].get("body")]})
    return calls


def evaluate(project_kind: str, cases: list[dict[str, Any]], output_schema: dict[str, Any],
             parsed: dict[str, Any] | None) -> dict[str, Any]:
    """Host-side, deterministic comparison of sandbox results with expected values."""
    if parsed is None:
        return {"passed": 0, "failed": len(cases), "total": len(cases), "load_error": "no harness result (crash/timeout)",
                "cases": []}
    if parsed.get("load_error"):
        return {"passed": 0, "failed": len(cases), "total": len(cases), "load_error": parsed["load_error"], "cases": []}
    out = []
    for i, (case, res) in enumerate(zip(cases, parsed.get("results", []))):
        problems: list[str] = []
        if case.get("expect_error"):
            if res["ok"]:
                problems.append("expected an error, tool returned a result")
        elif not res["ok"]:
            problems.append(res.get("error", "error"))
        else:
            actual = res["output"]
            expected = case.get("expected_request") if "request_input" in case else case.get("expected")
            problems += checks.matches(expected, actual, float(case.get("tolerance", 1e-6)))
            is_result_case = project_kind == ForgeKind.TOOL.value or "response" in case
            if is_result_case:
                try:
                    jsonschema.validate(actual, output_schema)
                except jsonschema.ValidationError as exc:
                    problems.append(f"output violates output schema: {exc.message}"[:300])
        out.append({"case": i, "name": case.get("name", f"case {i}"), "passed": not problems,
                    "problems": problems[:10], "ms": res.get("ms"),
                    "output_preview": json.dumps(res.get("output"), default=str)[:400] if res.get("ok") else None})
    missing = len(cases) - len(out)
    passed = sum(1 for c in out if c["passed"])
    return {"passed": passed, "failed": len(cases) - passed, "total": len(cases), "missing_results": missing,
            "cases": out, "tool_stdout": (parsed.get("tool_stdout") or "")[:1000]}


def test_version(project_id: uuid.UUID, version: int, *, cancel: Any = None,
                 actor_user_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Run the project's test cases against one version in the sandbox (own transactions)."""
    with session_scope() as s:
        p = get_project(s, project_id)
        v = get_version(s, project_id, version)
        if not v.static_check.get("ok"):
            return {"status": "rejected", "reason": "static check failed", "static_check": v.static_check}
        source, cases, kind, schema = v.source_code, list(p.test_cases), p.kind, dict(p.output_schema)
        p.status = ForgeStatus.TESTING.value
    started = time.monotonic()
    try:
        raw = run_in_sandbox(source, _calls_for_cases(kind, cases), cancel=cancel)
    except docker.SandboxUnavailable as exc:
        with session_scope() as s:
            p = get_project(s, project_id)
            p.status = ForgeStatus.DEVELOPING.value
            _history(p, "test_blocked", False, version=version, reason=str(exc)[:200])
        raise AppError(f"Sandbox unavailable: {exc}", code="sandbox_unavailable") from exc
    report = evaluate(kind, cases, schema, raw["parsed"])
    report["sandbox"] = raw["sandbox"]
    report["wall_s"] = round(time.monotonic() - started, 2)
    report["test_cases_author"] = None
    passed_all = report["total"] > 0 and report["passed"] == report["total"]
    with session_scope() as s:
        p = get_project(s, project_id)
        v = get_version(s, project_id, version)
        report["test_cases_author"] = p.test_cases_author
        v.test_report = report
        v.status = "passed" if passed_all else "failed"
        if passed_all:
            p.status = ForgeStatus.VALIDATED.value if p.kind == ForgeKind.TOOL.value else ForgeStatus.UNVERIFIED.value
            if p.kind == ForgeKind.CONNECTOR.value:
                _history(p, "connector_offline_tests_passed", False, version=version,
                         note="fixture tests passed; live verification against the real service still required")
        elif p.status == ForgeStatus.TESTING.value:
            p.status = ForgeStatus.DEVELOPING.value
        _history(p, "tested", False, version=version, passed=report["passed"], total=report["total"],
                 container=raw["container"])
        audit(s, action="forge.test", actor_user_id=actor_user_id, actor_type="user" if actor_user_id else "system",
              target_type="forge_project", target_id=project_id,
              details={"version": version, "passed": report["passed"], "total": report["total"]})
        record_event(s, "forge.tested", agent_id=p.agent_id, actor_user_id=actor_user_id,
                     payload={"project_id": str(project_id), "version": version, "passed": report["passed"],
                              "total": report["total"]})
    return {"status": "passed" if passed_all else "failed", "report": report}


# ----------------------------------------------------------------- model development


CODER_SYSTEM = (
    "You are a careful Python engineer inside NEMESIS. Write a small, self-contained Python 3 module. "
    "Rules: only import from this list: " + ", ".join(sorted(checks.ALLOWED_IMPORTS - {"__future__"})) + ". "
    "No file, network, OS or subprocess access. No eval/exec/open/getattr. No dunder attributes. "
    "Return ONLY the module source in one ```python code block."
)


def _contract(kind: str) -> str:
    if kind == ForgeKind.TOOL.value:
        return "Define `def run(args: dict) -> dict:` that returns a JSON-serialisable dict matching the output schema."
    return ("Define `def build_request(args: dict) -> dict` returning {\"method\": \"GET\", \"path\": str, "
            "\"params\": dict} and `def parse(status: int, body) -> dict` that turns the API response body into a "
            "dict matching the output schema. Raise ValueError for non-2xx status.")


def _prompt(p: ForgeProject, previous: ForgeVersion | None) -> str:
    examples = []
    for c in p.test_cases[:4]:
        examples.append({k: v for k, v in c.items() if k in ("input", "expected", "request_input", "expected_request",
                                                            "response", "expect_error")})
    parts = [
        f"Task: {p.objective}",
        _contract(p.kind),
        f"Input JSON schema: {json.dumps(p.input_schema)[:2500]}",
        f"Output JSON schema: {json.dumps(p.output_schema)[:2500]}",
        f"Examples (input -> expected output subset): {json.dumps(examples)[:3500]}",
    ]
    if p.kind == ForgeKind.CONNECTOR.value:
        parts.append(f"API description: {json.dumps(p.spec)[:2000]}")
    if previous is not None:
        rep = previous.test_report or {}
        failures = [c for c in rep.get("cases", []) if not c.get("passed")][:5]
        parts.append("Your previous version FAILED. Fix it.")
        parts.append(f"Previous code:\n```python\n{previous.source_code[:6000]}\n```")
        if previous.static_check and not previous.static_check.get("ok"):
            parts.append(f"Static check issues: {previous.static_check.get('issues')}")
        if rep.get("load_error"):
            parts.append(f"Load error: {str(rep['load_error'])[-800:]}")
        if failures:
            parts.append(f"Failing cases: {json.dumps(failures)[:2500]}")
    return "\n\n".join(parts)


def generate_version(project_id: uuid.UUID, *, agent_id: uuid.UUID, previous: int | None, cancel: Any,
                     stats: Any, max_model_calls: int) -> int:
    """Ask the agent's routed CODING model for an implementation (own transaction)."""
    from nemesis.brain import routing
    from nemesis.brain.adapters import Message

    with session_scope() as s:
        p = get_project(s, project_id)
        agent = s.get(Agent, agent_id)
        if agent is None:
            raise NotFoundError("Agent not found")
        prev = get_version(s, project_id, previous) if previous else None
        prompt = _prompt(p, prev)
        text, by = routing.generate_text_routed(
            s, agent, ModelTaskKind.CODING, [Message("system", CODER_SYSTEM), Message("user", prompt)],
            stats=stats, max_model_calls=max_model_calls, max_tokens=get_settings().forge_max_output_tokens, temperature=0.2,
            cancel=cancel)
    source = checks.extract_code(text)
    empty = not source.strip()
    with session_scope() as s:
        p = get_project(s, project_id)
        p.attempts += 1
        v = add_version(s, p, source, method="model_repair" if previous else "model", generated_by=by,
                        notes=f"generated by agent {agent_id}" + (f" repairing v{previous}" if previous else "")
                        + ("; the model returned no code (output empty after removing private reasoning — "
                           "possibly exhausted NEMESIS_FORGE_MAX_OUTPUT_TOKENS while thinking)" if empty else ""))
        return v.version


def develop(project_id: uuid.UUID, *, agent_id: uuid.UUID, cancel: Any = None, max_repairs: int | None = None,
            max_model_calls: int = 4) -> dict[str, Any]:
    """Generate → static check → sandbox tests → bounded repair loop."""
    from nemesis.brain.service import CallStats

    stats = CallStats()
    repairs = get_settings().forge_max_repair_attempts if max_repairs is None else max_repairs
    log: list[dict[str, Any]] = []
    previous: int | None = None
    for attempt in range(repairs + 1):
        if cancel and cancel():
            break
        version = generate_version(project_id, agent_id=agent_id, previous=previous, cancel=cancel, stats=stats,
                                   max_model_calls=max_model_calls)
        with session_scope() as s:
            static = get_version(s, project_id, version).static_check
        if not static.get("ok"):
            log.append({"version": version, "static_ok": False, "issues": static.get("issues", [])[:5]})
            previous = version
            continue
        result = test_version(project_id, version, cancel=cancel)
        rep = result.get("report", {})
        log.append({"version": version, "static_ok": True, "status": result["status"],
                    "passed": rep.get("passed"), "total": rep.get("total")})
        if result["status"] == "passed":
            with session_scope() as s:
                p = get_project(s, project_id)
                if p.active_version is None:
                    p.active_version = version
            return {"status": "passed", "version": version, "attempts": log, "model_calls": stats.model_calls,
                    "tokens": stats.input_tokens + stats.output_tokens}
        previous = version
    with session_scope() as s:
        p = get_project(s, project_id)
        if p.status not in (ForgeStatus.REGISTERED.value, ForgeStatus.VALIDATED.value):
            p.status = ForgeStatus.FAILED.value
        _history(p, "development_failed", False, attempts=len(log))
        record_event(s, "forge.development_failed", agent_id=agent_id,
                     payload={"project_id": str(project_id), "attempts": len(log)})
    return {"status": "failed", "attempts": log, "model_calls": stats.model_calls,
            "tokens": stats.input_tokens + stats.output_tokens}


# ----------------------------------------------------------------- registration


def _register_record(session: Session, p: ForgeProject, v: ForgeVersion) -> CapabilityDefinitionRecord:
    key = capability_key(p)
    rep = v.test_report or {}
    values = dict(
        name=p.name, description=p.objective[:2000], version=str(v.version),
        category="custom_tools" if p.kind == ForgeKind.TOOL.value else "api_integration",
        input_schema=p.input_schema, output_schema=p.output_schema, adapter="nemesis.forge.runtime",
        required_permissions=["sandbox.execute"] + (["web.read_public"] if p.kind == ForgeKind.CONNECTOR.value else []),
        dependencies=[], resource_requirements={"sandbox_seconds": 60, "capability_calls": 1},
        estimated_cost={"currency": "none", "amount": 0}, timeout_seconds=90, supports_cancellation=True,
        validation_status="tested", trust_status="forged_sandbox_validated",
        availability=CapabilityAvailability.ACTIVE.value, availability_reason="",
        license="generated-internal", provenance={
            "origin": "tool_forge", "project_id": str(p.id), "version": v.version, "sha256": v.sha256,
            "generation_method": v.generation_method, "generated_by": v.generated_by,
            "tests": {"passed": rep.get("passed"), "total": rep.get("total"), "author": p.test_cases_author}},
        installation_status="installed", owner="nemesis-forge", compatibility={"sandbox_image": get_settings().sandbox_image},
        risk_level="medium", requires_network=p.kind == ForgeKind.CONNECTOR.value, requires_sandbox=True,
        requires_owner_authorization=False, is_paid=False, source="forge", forge_project_id=p.id,
    )
    row = session.get(CapabilityDefinitionRecord, key)
    if row is None:
        row = CapabilityDefinitionRecord(key=key, **values)
        session.add(row)
    else:
        for k, val in values.items():
            setattr(row, k, val)
        row.admin_suspended = False
    return row


def register(session: Session, project_id: uuid.UUID, *, version: int | None = None,
             actor_user_id: uuid.UUID | None = None, actor_agent_id: uuid.UUID | None = None) -> CapabilityDefinitionRecord:
    p = get_project(session, project_id)
    number = version or p.active_version
    if number is None:
        raise AppError("No validated version to register", code="forge_not_validated")
    v = get_version(session, project_id, number)
    if v.status != "passed":
        raise AppError("Only versions that passed their sandbox tests can be registered", code="forge_not_validated")
    if p.kind == ForgeKind.CONNECTOR.value and not p.spec.get("live_verified"):
        raise AppError("Connector has only passed offline fixture tests; run live verification first "
                       "(status stays 'unverified')", code="connector_unverified")
    row = _register_record(session, p, v)
    p.active_version = number
    p.capability_key = row.key
    p.status = ForgeStatus.REGISTERED.value
    _history(p, "registered", False, version=number, capability=row.key,
             by="owner" if actor_user_id else f"agent {actor_agent_id}")
    session.flush()
    audit(session, action="forge.register", actor_user_id=actor_user_id, actor_type="user" if actor_user_id else "agent",
          target_type="capability", target_id=row.key,
          details={"project_id": str(p.id), "version": number, "sha256": v.sha256,
                   "agent_id": str(actor_agent_id) if actor_agent_id else None})
    record_event(session, "capability.registered", agent_id=p.agent_id, actor_user_id=actor_user_id,
                 payload={"capability": row.key, "project_id": str(p.id), "version": number})
    return row


def rollback(session: Session, project_id: uuid.UUID, version: int, *, actor_user_id: uuid.UUID) -> ForgeProject:
    p = get_project(session, project_id)
    v = get_version(session, project_id, version)
    if v.status != "passed":
        raise AppError("Can only roll back to a version that passed its tests", code="forge_not_validated")
    previous = p.active_version
    p.active_version = version
    if p.capability_key and p.status == ForgeStatus.REGISTERED.value:
        _register_record(session, p, v)
    _history(p, "rollback", False, from_version=previous, to_version=version)
    audit(session, action="forge.rollback", actor_user_id=actor_user_id, target_type="forge_project", target_id=p.id,
          details={"from": previous, "to": version})
    record_event(session, "forge.rolled_back", actor_user_id=actor_user_id,
                 payload={"project_id": str(p.id), "from": previous, "to": version})
    return p


def disable(session: Session, project_id: uuid.UUID, *, actor_user_id: uuid.UUID) -> ForgeProject:
    p = get_project(session, project_id)
    if p.capability_key:
        row = session.get(CapabilityDefinitionRecord, p.capability_key)
        if row is not None:
            row.availability = CapabilityAvailability.SUSPENDED.value
            row.admin_suspended = True
    p.status = ForgeStatus.DISABLED.value
    _history(p, "disabled", False)
    audit(session, action="forge.disable", actor_user_id=actor_user_id, target_type="forge_project", target_id=p.id)
    record_event(session, "forge.disabled", actor_user_id=actor_user_id, payload={"project_id": str(p.id)})
    return p


def mark_live_verified(session: Session, project_id: uuid.UUID, result: dict[str, Any], *,
                       actor_user_id: uuid.UUID | None) -> ForgeProject:
    p = get_project(session, project_id)
    ok = bool(result.get("ok"))
    p.spec = {**p.spec, "live_verified": ok, "live_check": result}
    if ok and p.status == ForgeStatus.UNVERIFIED.value:
        p.status = ForgeStatus.VALIDATED.value
    _history(p, "live_verification", False, ok=ok, detail=str(result.get("error") or "")[:200])
    audit(session, action="forge.connector_verify", actor_user_id=actor_user_id, target_type="forge_project",
          target_id=p.id, outcome="success" if ok else "failure", details={"ok": ok})
    record_event(session, "forge.connector_verified" if ok else "forge.connector_unverified",
                 actor_user_id=actor_user_id, payload={"project_id": str(p.id), "ok": ok})
    return p


def export_zip(session: Session, project_id: uuid.UUID) -> bytes:
    p = get_project(session, project_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", json.dumps(serialize(p, detail=True), indent=2, default=str))
        for v in versions(session, project_id):
            z.writestr(f"v{v.version}/tool.py", v.source_code)
            z.writestr(f"v{v.version}/version.json", json.dumps(serialize_version(v), indent=2, default=str))
    return buf.getvalue()


def serialize_version(v: ForgeVersion, include_source: bool = True) -> dict[str, Any]:
    out = {"version": v.version, "generation_method": v.generation_method, "generated_by": v.generated_by,
           "status": v.status, "static_check": v.static_check, "test_report": v.test_report, "sha256": v.sha256,
           "notes": v.notes, "created_at": v.created_at.isoformat() if v.created_at else None}
    if include_source:
        out["source_code"] = v.source_code
    return out


def serialize(p: ForgeProject, detail: bool = False) -> dict[str, Any]:
    out = {"id": str(p.id), "kind": p.kind, "slug": p.slug, "name": p.name, "objective": p.objective,
           "agent_id": str(p.agent_id) if p.agent_id else None, "status": p.status,
           "active_version": p.active_version, "capability_key": p.capability_key, "attempts": p.attempts,
           "test_cases_author": p.test_cases_author, "test_case_count": len(p.test_cases),
           "acquisition_project_id": str(p.acquisition_project_id) if p.acquisition_project_id else None,
           "created_at": p.created_at.isoformat() if p.created_at else None,
           "updated_at": p.updated_at.isoformat() if p.updated_at else None}
    if detail:
        spec = {k: v for k, v in p.spec.items()}
        out.update(input_schema=p.input_schema, output_schema=p.output_schema, test_cases=p.test_cases,
                   spec=spec, history=p.history)
    return out
