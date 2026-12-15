"""Central capability execution broker (Phase 03).

Every capability invocation — from a cognitive cycle, a research workflow, a
skill workflow or an owner's manual run — passes through ``invoke``:

discovery → availability → suspension → cancellation / emergency stop →
permission (grant or autonomy policy) → restricted-scope authorization →
policy daily limits → budget → input-schema validation → execution record →
routing (inline transaction or isolated runner with timeout + cancellation) →
output validation → artifact registration → usage/error history → audit +
system event.

Model-generated capability names and arguments are data: an unknown name is
never executed (the cognitive engine records it as a capability request), and
arguments are validated against the capability's schema before any handler
runs. The agent id always comes from the execution context, never from
arguments.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import replace
from typing import Any

import jsonschema
from pydantic import ValidationError
from sqlalchemy.orm import Session

from nemesis.audit.service import audit
from nemesis.capabilities import catalog, policies
from nemesis.capabilities.runtime import CapabilityContext, CapabilityDefinition
from nemesis.cognition.schemas import TaskResult
from nemesis.core.database import session_scope
from nemesis.core.errors import AppError
from nemesis.core.time import utcnow
from nemesis.domain.enums import AgentLifecycleState, AuthorizationStatus, ExecutionStatus
from nemesis.domain.models import Agent, AuthorizationRequest, CapabilityDefinitionRecord, CapabilityExecution
from nemesis.events.service import record_event
from nemesis.resources import budget

logger = logging.getLogger("nemesis.capabilities.broker")

MAX_STORED_OUTPUT_CHARS = 24_000
MAX_STORED_ARG_CHARS = 2_000
# Error codes that count as "denied" (policy decisions, not failures).
DENIED_CODES = {"permission_denied", "budget_exceeded", "suspended", "emergency_stop", "policy_limit",
                "agent_not_runnable"}


class CapabilityCancelled(Exception):
    """Raised by isolated handlers when ctx.cancelled() becomes true."""


class CapabilityFailure(AppError):
    """Expected handler failure with a stable code (e.g. unsafe_url, sandbox_unavailable)."""


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= MAX_STORED_ARG_CHARS else value[:MAX_STORED_ARG_CHARS] + f"…[{len(value)} chars]"
    if isinstance(value, dict):
        return {str(k): _redact(v) for k, v in list(value.items())[:50]}
    if isinstance(value, list):
        return [_redact(v) for v in value[:50]]
    return value


def _bounded_output(output: Any) -> dict[str, Any] | None:
    if output is None:
        return None
    text = json.dumps(output, default=str)
    if len(text) <= MAX_STORED_OUTPUT_CHARS:
        return output if isinstance(output, dict) else {"value": output}
    return {"_truncated": True, "_size": len(text), "preview": text[:MAX_STORED_OUTPUT_CHARS]}


def _validate_input(defn: CapabilityDefinition, arguments: dict[str, Any]) -> Any:
    schema = getattr(defn, "json_input_schema", None)
    if schema is not None:  # forged tools: JSON Schema
        jsonschema.validate(arguments, schema)
        return arguments
    return defn.input_model.model_validate(arguments or {})


def _validate_output(defn: CapabilityDefinition, output: Any) -> Any:
    if defn.output_model is not None:
        return defn.output_model.model_validate(output).model_dump(mode="json")
    schema = getattr(defn, "json_output_schema", None)
    if schema is not None:
        jsonschema.validate(output, schema)
    return output


def make_cancel(execution_id: uuid.UUID, agent_id: uuid.UUID | None, extra: Any = None) -> Any:
    """Cancellation predicate checked by isolated handlers between steps."""
    from nemesis.scheduler import queue

    def check() -> bool:
        if extra is not None and extra():
            return True
        with session_scope() as s:
            ex = s.get(CapabilityExecution, execution_id)
            if ex is None or _cancel_requested(ex):
                return True
            if queue.scheduler_settings(s)["emergency_stop"]:
                return True
            if agent_id is not None:
                agent = s.get(Agent, agent_id)
                if agent is None or agent.lifecycle_state in (AgentLifecycleState.PAUSED.value,
                                                              AgentLifecycleState.ARCHIVED.value):
                    return True
        return False

    return check


def _cancel_requested(ex: CapabilityExecution) -> bool:
    return bool(ex.resource_usage.get("cancel_requested"))


def request_cancel(session: Session, execution_id: uuid.UUID, *, actor_user_id: uuid.UUID | None) -> CapabilityExecution:
    ex = session.get(CapabilityExecution, execution_id)
    if ex is None:
        from nemesis.core.errors import NotFoundError

        raise NotFoundError("Execution not found")
    if ex.status != ExecutionStatus.RUNNING.value:
        raise AppError(f"Execution is already {ex.status}", code="not_running")
    ex.resource_usage = {**ex.resource_usage, "cancel_requested": True, "cancel_requested_at": utcnow().isoformat()}
    audit(session, action="capability.cancel_request", actor_user_id=actor_user_id, target_type="capability_execution",
          target_id=ex.id, details={"capability": ex.capability_key})
    record_event(session, "capability.cancel_requested", agent_id=ex.agent_id, actor_user_id=actor_user_id,
                 payload={"execution_id": str(ex.id), "capability": ex.capability_key})
    return ex


def _audit_and_event(session: Session, ctx: CapabilityContext, capability_id: str, status: str, code: str | None,
                     execution_id: uuid.UUID | None, how: str | None = None) -> None:
    outcome = {"succeeded": "success", "denied": "denied", "awaiting_authorization": "denied"}.get(status, "error")
    audit(session, action="capability.execute", actor_type=ctx.actor if ctx.actor in ("agent", "owner") else "agent",
          actor_user_id=ctx.actor_user_id, outcome=outcome, target_type="agent", target_id=ctx.agent_id,
          details={"capability": capability_id, "cycle_id": str(ctx.cycle_id) if ctx.cycle_id else None,
                   "execution_id": str(execution_id) if execution_id else None, "status": status,
                   "error_code": code, "permitted_by": how})
    event = "capability.executed" if status == "succeeded" else (
        "capability.denied" if status in ("denied", "awaiting_authorization") else "capability.failed")
    record_event(session, event, agent_id=ctx.agent_id, actor_user_id=ctx.actor_user_id,
                 payload={"capability": capability_id, "status": status, "error_code": code,
                          "execution_id": str(execution_id) if execution_id else None})


def _touch_record(session: Session, capability_id: str, ok: bool, error: str | None) -> None:
    rec = session.get(CapabilityDefinitionRecord, capability_id)
    if rec is None:
        return
    rec.usage_count += 1
    rec.last_used_at = utcnow()
    if not ok:
        rec.error_count += 1
        rec.last_error = (error or "")[:500]


def _deny(session: Session, ctx: CapabilityContext, capability_id: str, version: str, arguments: dict[str, Any],
          code: str, error: str, started: float, status: ExecutionStatus = ExecutionStatus.DENIED) -> TaskResult:
    """Record a refused invocation (auditable denied-operations trail)."""
    ex = CapabilityExecution(capability_key=capability_id[:120], capability_version=version, agent_id=ctx.agent_id,
                             cycle_id=ctx.cycle_id, job_id=ctx.job_id, actor=ctx.actor, actor_user_id=ctx.actor_user_id,
                             status=status.value, arguments=_redact(arguments or {}), error_code=code, error=error[:1000],
                             duration_ms=int((time.perf_counter() - started) * 1000), finished_at=utcnow())
    session.add(ex)
    session.flush()
    _audit_and_event(session, ctx, capability_id, status.value, code, ex.id)
    return TaskResult(capability=capability_id, ok=False, error=error, error_code=code, execution_id=str(ex.id),
                      status=status.value, duration_ms=ex.duration_ms or 0)


def _authorization_request(session: Session, ctx: CapabilityContext, defn: CapabilityDefinition,
                           arguments: dict[str, Any], started: float) -> TaskResult:
    pending = session.query(AuthorizationRequest).filter(
        AuthorizationRequest.agent_id == ctx.agent_id, AuthorizationRequest.capability_key == defn.id,
        AuthorizationRequest.status == AuthorizationStatus.PENDING.value).all()
    for req in pending:
        if req.arguments == arguments:
            return TaskResult(capability=defn.id, ok=False, error="An identical authorization request is already pending",
                              error_code="authorization_pending", status=ExecutionStatus.AWAITING_AUTHORIZATION.value,
                              output={"authorization_request_id": str(req.id), "duplicate": True})
    req = AuthorizationRequest(agent_id=ctx.agent_id, capability_key=defn.id, arguments=arguments,
                               restricted_scope=defn.restricted_scope,
                               reason=f"Agent invoked restricted capability ({policies.RESTRICTED_SCOPES[defn.restricted_scope]})")
    session.add(req)
    session.flush()
    record_event(session, "authorization.requested", agent_id=ctx.agent_id,
                 payload={"authorization_request_id": str(req.id), "capability": defn.id, "scope": defn.restricted_scope})
    result = _deny(session, ctx, defn.id, defn.version, arguments, "authorization_required",
                   f"Owner authorization required ({defn.restricted_scope}); request {req.id} created", started,
                   ExecutionStatus.AWAITING_AUTHORIZATION)
    result.output = {"authorization_request_id": str(req.id)}
    return result


def invoke(session: Session, ctx: CapabilityContext, capability_id: str, arguments: dict[str, Any] | None,
           *, cancel: Any = None) -> TaskResult:
    """Run one capability. Never raises for expected failures; returns a TaskResult."""
    started = time.perf_counter()
    arguments = arguments if isinstance(arguments, dict) else {}
    catalog.load_plugins()
    defn = catalog.resolve(session, capability_id) if isinstance(capability_id, str) else None
    if defn is None:
        return _deny(session, ctx, str(capability_id), "", arguments, "unknown_capability",
                     f"Capability '{capability_id}' does not exist in the registry", started, ExecutionStatus.FAILED)
    record = session.get(CapabilityDefinitionRecord, defn.id)
    if record is not None and record.admin_suspended:
        return _deny(session, ctx, defn.id, defn.version, arguments, "suspended", "Capability is suspended", started)
    available, reason = defn.current_availability()
    if not available:
        return _deny(session, ctx, defn.id, defn.version, arguments, "unavailable",
                     f"Capability is not available: {reason}", started, ExecutionStatus.FAILED)

    agent = session.get(Agent, ctx.agent_id)
    if agent is None:
        return _deny(session, ctx, defn.id, defn.version, arguments, "agent_not_runnable", "Agent not found", started)
    from nemesis.scheduler import queue

    if queue.scheduler_settings(session)["emergency_stop"]:
        return _deny(session, ctx, defn.id, defn.version, arguments, "emergency_stop",
                     "Emergency stop is active: no tool actions are executed", started)
    if agent.lifecycle_state in (AgentLifecycleState.PAUSED.value, AgentLifecycleState.ARCHIVED.value):
        return _deny(session, ctx, defn.id, defn.version, arguments, "agent_not_runnable",
                     f"Agent is {agent.lifecycle_state}", started)
    if ctx.cancelled() or (cancel is not None and cancel()):
        return _deny(session, ctx, defn.id, defn.version, arguments, "cancelled", "Execution cancelled before start",
                     started, ExecutionStatus.CANCELLED)

    # Owner-invoked runs act ON BEHALF of the agent: the agent's permissions still apply.
    allowed, how = policies.permits(session, agent, defn)
    if not allowed:
        return _deny(session, ctx, defn.id, defn.version, arguments, "permission_denied",
                     f"Agent is not permitted to use this capability ({how})", started)
    if ctx.authorization_id is not None:
        auth = session.get(AuthorizationRequest, ctx.authorization_id)
        if (auth is None or auth.status != AuthorizationStatus.APPROVED.value or auth.agent_id != ctx.agent_id
                or auth.capability_key != defn.id or auth.arguments != arguments):
            return _deny(session, ctx, defn.id, defn.version, arguments, "authorization_invalid",
                         "Authorization is not approved for exactly this agent, capability and arguments", started)
        how = f"{how}; owner-approved authorization {auth.id}"
    elif defn.restricted_scope:
        if ctx.actor != "owner":
            return _authorization_request(session, ctx, defn, arguments, started)
        how = f"{how}; owner-invoked restricted action ({defn.restricted_scope})"
    limit = policies.check_daily_limits(session, agent, defn)
    if limit:
        return _deny(session, ctx, defn.id, defn.version, arguments, "budget_exceeded", limit, started)
    try:
        if defn.isolated:
            b = budget.agent_budget(session, agent.id)  # no row lock held across slow I/O
            if b.max_tool_calls and b.used_tool_calls >= b.max_tool_calls:
                raise budget.BudgetExceededError("Agent capability call budget exhausted")
        else:
            budget.check_capability_call(session, agent.id)
    except budget.BudgetExceededError as exc:
        return _deny(session, ctx, defn.id, defn.version, arguments, "budget_exceeded", exc.message, started)
    try:
        args = _validate_input(defn, arguments)
    except (ValidationError, jsonschema.ValidationError) as exc:
        msg = exc.errors()[0].get("msg", "invalid") if isinstance(exc, ValidationError) else exc.message
        return _deny(session, ctx, defn.id, defn.version, arguments, "invalid_arguments",
                     f"Invalid arguments: {msg}"[:300], started, ExecutionStatus.FAILED)

    if defn.isolated:
        return _run_isolated(session, ctx, defn, arguments, args, started, how, cancel)
    return _run_inline(session, ctx, defn, arguments, args, started, how)


def _run_inline(session: Session, ctx: CapabilityContext, defn: CapabilityDefinition, raw: dict[str, Any], args: Any,
                started: float, how: str | None) -> TaskResult:
    ex = CapabilityExecution(capability_key=defn.id, capability_version=defn.version, agent_id=ctx.agent_id,
                             cycle_id=ctx.cycle_id, job_id=ctx.job_id, actor=ctx.actor, actor_user_id=ctx.actor_user_id,
                             arguments=_redact(raw))
    session.add(ex)
    session.flush()
    ctx = replace(ctx, execution_id=ex.id)
    savepoint = session.begin_nested()
    code: str | None = None
    error: str | None = None
    output: Any = None
    try:
        output = _validate_output(defn, defn.handler(session, ctx, args))
        savepoint.commit()
        status = ExecutionStatus.SUCCEEDED
    except AppError as exc:
        savepoint.rollback()
        status, code, error = ExecutionStatus.FAILED, exc.code, exc.message
    except (ValidationError, jsonschema.ValidationError) as exc:
        savepoint.rollback()
        status, code, error = ExecutionStatus.FAILED, "invalid_output", f"Output failed schema validation: {exc}"[:300]
    except Exception as exc:  # unexpected: record safely, never crash the caller
        savepoint.rollback()
        logger.exception("capability_failed", extra={"capability": defn.id})
        status, code, error = ExecutionStatus.FAILED, "internal_error", f"Internal error ({type(exc).__name__})"
    budget.charge_capability_call(session, ctx.agent_id)
    ex.status = status.value
    ex.output = _bounded_output(output) if status is ExecutionStatus.SUCCEEDED else None
    ex.error_code, ex.error = code, error
    ex.duration_ms = int((time.perf_counter() - started) * 1000)
    ex.finished_at = utcnow()
    if isinstance(output, dict) and isinstance(output.get("artifact_ids"), list):
        ex.artifact_ids = [str(a) for a in output["artifact_ids"]][:50]
    _touch_record(session, defn.id, status is ExecutionStatus.SUCCEEDED, error)
    _audit_and_event(session, ctx, defn.id, status.value, code, ex.id, how)
    return TaskResult(capability=defn.id, ok=status is ExecutionStatus.SUCCEEDED, output=output, error=error,
                      error_code=code, duration_ms=ex.duration_ms, execution_id=str(ex.id), status=status.value)


def _run_isolated(session: Session, ctx: CapabilityContext, defn: CapabilityDefinition, raw: dict[str, Any], args: Any,
                  started: float, how: str | None, cancel: Any) -> TaskResult:
    # The execution row is committed on its own so the UI and the cancel API see it while it runs.
    with session_scope() as s:
        ex = CapabilityExecution(capability_key=defn.id, capability_version=defn.version, agent_id=ctx.agent_id,
                                 cycle_id=ctx.cycle_id, job_id=ctx.job_id, actor=ctx.actor,
                                 actor_user_id=ctx.actor_user_id, arguments=_redact(raw),
                                 sandbox="docker" if defn.requires_sandbox else None)
        s.add(ex)
        s.flush()
        execution_id = ex.id
    outer_cancel = ctx.cancel
    stop = threading.Event()

    def combined_extra() -> bool:
        return stop.is_set() or bool(outer_cancel and outer_cancel()) or bool(cancel and cancel())

    run_ctx = replace(ctx, execution_id=execution_id, deadline=time.monotonic() + defn.timeout_seconds,
                      cancel=make_cancel(execution_id, ctx.agent_id, combined_extra))
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["output"] = _validate_output(defn, defn.handler(run_ctx, args))
        except BaseException as exc:  # noqa: BLE001 - transported to the caller thread
            box["exc"] = exc

    thread = threading.Thread(target=target, name=f"cap-{defn.id}-{execution_id}", daemon=True)
    thread.start()
    thread.join(timeout=defn.timeout_seconds + 15)
    code: str | None = None
    error: str | None = None
    output: Any = None
    if thread.is_alive():
        stop.set()  # the handler stops at its next cancellation check
        status, code, error = ExecutionStatus.TIMEOUT, "timeout", f"Capability exceeded its {defn.timeout_seconds}s timeout"
    elif "exc" in box:
        exc = box["exc"]
        if isinstance(exc, CapabilityCancelled):
            status, code, error = ExecutionStatus.CANCELLED, "cancelled", str(exc) or "Execution cancelled"
        elif isinstance(exc, budget.BudgetExceededError):
            status, code, error = ExecutionStatus.DENIED, "budget_exceeded", exc.message
        elif isinstance(exc, AppError):
            status, code, error = ExecutionStatus.FAILED, exc.code, exc.message
        elif isinstance(exc, (ValidationError, jsonschema.ValidationError)):
            status, code, error = ExecutionStatus.FAILED, "invalid_output", f"Output failed schema validation: {exc}"[:300]
        else:
            logger.error("capability_failed", exc_info=exc, extra={"capability": defn.id})
            status, code, error = ExecutionStatus.FAILED, "internal_error", f"Internal error ({type(exc).__name__})"
    else:
        status, output = ExecutionStatus.SUCCEEDED, box.get("output")
    duration_ms = int((time.perf_counter() - started) * 1000)
    with session_scope() as s:
        ex = s.get(CapabilityExecution, execution_id)
        ex.status = status.value
        ex.output = _bounded_output(output) if status is ExecutionStatus.SUCCEEDED else None
        ex.error_code, ex.error = code, error
        ex.duration_ms = duration_ms
        ex.finished_at = utcnow()
        if isinstance(output, dict):
            if isinstance(output.get("artifact_ids"), list):
                ex.artifact_ids = [str(a) for a in output["artifact_ids"]][:50]
            if isinstance(output.get("resource_usage"), dict):
                ex.resource_usage = {**ex.resource_usage, **output["resource_usage"]}
        budget.charge_capability_call(s, ctx.agent_id)
        if defn.requires_sandbox:
            budget.charge_runtime(s, ctx.agent_id, duration_ms // 1000)
        _touch_record(s, defn.id, status is ExecutionStatus.SUCCEEDED, error)
        _audit_and_event(s, ctx, defn.id, status.value, code, execution_id, how)
    return TaskResult(capability=defn.id, ok=status is ExecutionStatus.SUCCEEDED, output=output, error=error,
                      error_code=code, duration_ms=duration_ms, execution_id=str(execution_id), status=status.value)


def serialize_execution(ex: CapabilityExecution) -> dict[str, Any]:
    return {
        "id": str(ex.id), "capability": ex.capability_key, "version": ex.capability_version,
        "agent_id": str(ex.agent_id) if ex.agent_id else None, "cycle_id": str(ex.cycle_id) if ex.cycle_id else None,
        "actor": ex.actor, "status": ex.status, "arguments": ex.arguments, "output": ex.output,
        "error_code": ex.error_code, "error": ex.error, "duration_ms": ex.duration_ms, "sandbox": ex.sandbox,
        "artifact_ids": ex.artifact_ids, "resource_usage": ex.resource_usage,
        "cancel_requested": bool(ex.resource_usage.get("cancel_requested")),
        "created_at": ex.created_at.isoformat(), "finished_at": ex.finished_at.isoformat() if ex.finished_at else None,
    }
