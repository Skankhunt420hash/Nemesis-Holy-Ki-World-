"""Agent Cognitive Engine: one bounded, cancellable cycle.

Observe → retrieve memories → identify objectives → evaluate capabilities →
select task & plan (model) → [review plan (DEEP THINKING)] → execute authorized
operations → evaluate (model) → save outcomes → decide next step.

Bounds: max model calls, max operations, max runtime, retries, budgets,
cancellation (job cancel flag, agent paused/archived, emergency stop) and
lease loss. Each phase commits separately; no lock is held while the model runs.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.agents.lifecycle import TransitionActor
from nemesis.agents.service import get_agent, transition_agent
from nemesis.brain import service as brain_service
from nemesis.brain.adapters import Message
from nemesis.brain.errors import CancelledError, NoProviderError, PaidProviderBlockedError, ProviderError
from nemesis.capabilities import runtime as caps
from nemesis.cognition import goals as goal_service
from nemesis.cognition import messaging
from nemesis.cognition import prompts
from nemesis.cognition.modes import ModeProfile, resolve as resolve_mode
from nemesis.cognition.schemas import (
    AgentDecision,
    AgentEvaluation,
    AgentObservation,
    Limitation,
    LimitationType,
    NextStep,
    Outcome,
    PlanReview,
    TaskResult,
)
from nemesis.core.database import session_scope
from nemesis.core.time import utcnow
from nemesis.domain.enums import AgentLifecycleState as S
from nemesis.domain.enums import CycleStatus, GoalStatus, JobStatus, MemoryKind, MemoryTrust, ScheduleStatus
from nemesis.domain.models import Agent, CapabilityRequest, CognitiveCycle, SchedulerJob
from nemesis.events.service import EventSeverity, record_event
from nemesis.genesis.dna import current_dna
from nemesis.memory import service as memory
from nemesis.resources import budget
from nemesis.scheduler import queue

logger = logging.getLogger("nemesis.cognition")


class RuntimeLimitError(budget.BudgetExceededError):
    code = "runtime_limit"


@dataclass
class CycleRun:
    job_id: uuid.UUID
    agent_id: uuid.UUID
    worker_id: str
    cycle_id: uuid.UUID | None = None
    profile: ModeProfile | None = None
    started: float = field(default_factory=time.monotonic)
    stats: brain_service.CallStats = field(default_factory=brain_service.CallStats)
    goal_id: uuid.UUID | None = None

    def check(self) -> bool:
        """Cancellation / limit check. Returns True if the cycle must stop
        (used by the brain between model calls); raises for runtime limits."""
        assert self.profile is not None
        if time.monotonic() - self.started > self.profile.max_runtime_seconds:
            raise RuntimeLimitError("Cycle runtime limit reached")
        with session_scope() as s:
            if queue.scheduler_settings(s)["emergency_stop"]:
                return True
            if not queue.heartbeat(s, self.job_id, self.worker_id):
                return True
            agent = s.get(Agent, self.agent_id)
            return agent is None or agent.lifecycle_state in (S.PAUSED.value, S.ARCHIVED.value)

    def should_stop(self) -> bool:
        """Non-raising variant for capability handlers (runtime limit => stop)."""
        try:
            return self.check()
        except RuntimeLimitError:
            return True

    def guard(self) -> None:
        if self.check():
            raise CancelledError("Cycle cancelled (owner pause/stop, emergency stop or lost lease)")


# ----------------------------------------------------------------------------- helpers


def _agent_dict(agent: Agent) -> dict[str, Any]:
    ident = agent.identity
    return {
        "id": str(agent.id), "name": agent.name, "species": agent.species, "specialization": agent.specialization,
        "potential_specializations": agent.potential_specializations, "performance_mode": agent.performance_mode,
        "personality": ident.personality if ident else {}, "communication_style": ident.communication_style if ident else "",
        "interests": ident.interests if ident else [], "motivations": ident.motivations if ident else [],
        "biography": (ident.biography if ident else "")[:600],
    }


def _to_idle(session: Session, agent: Agent, reason: str) -> None:
    """Bring a working agent back to idle via valid transitions (runtime actor)."""
    state = S(agent.lifecycle_state)
    if state in (S.THINKING, S.EXECUTING, S.WAITING_FOR_APPROVAL):
        transition_agent(session, agent, S.PAUSED, actor=TransitionActor.RUNTIME, reason=reason)
        state = S.PAUSED
    if state in (S.QUEUED, S.PAUSED, S.COMPLETED, S.FAILED):
        transition_agent(session, agent, S.IDLE, actor=TransitionActor.RUNTIME, reason=reason)


def _observe(session: Session, run: CycleRun, agent: Agent, profile: ModeProfile, goal_hint: uuid.UUID | None) -> AgentObservation:
    active = goal_service.list_goals(session, agent.id, [GoalStatus.ACTIVE.value])
    proposed = goal_service.list_goals(session, agent.id, [GoalStatus.PROPOSED.value])
    focus = next((g for g in active if g.id == goal_hint), active[0] if active else None)
    run.goal_id = focus.id if focus else None
    query = " ".join([g.title for g in active[:3]] + [agent.specialization] + (agent.identity.interests[:3] if agent.identity else []))
    cfg = agent.memory_config or {}
    limit = cfg.get("retrieval_limit") if cfg.get("retrieval_limit") is not None else profile.memory_retrieval_limit
    mems = memory.search(session, agent.id, query, limit=limit, min_importance=float(cfg.get("min_importance") or 0))
    inbox = messaging.deliver_inbox(session, agent.id, limit=5)
    recent = session.scalars(select(CognitiveCycle).where(CognitiveCycle.agent_id == agent.id,
                                                          CognitiveCycle.id != run.cycle_id)
                             .order_by(CognitiveCycle.started_at.desc()).limit(3))
    open_reqs = session.scalars(select(CapabilityRequest.capability_name).where(
        CapabilityRequest.agent_id == agent.id, CapabilityRequest.status == "open")).all()
    b = budget.agent_budget(session, agent.id)
    dna = current_dna(session, agent.id)
    return AgentObservation(
        agent={**_agent_dict(agent), "lifecycle_state": agent.lifecycle_state},
        dna=dna.traits if dna else None,
        location={"world_id": str(agent.home_world_id) if agent.home_world_id else None,
                  "dimension_id": str(agent.dimension_id) if agent.dimension_id else None},
        active_goals=[{"id": str(g.id), "title": g.title, "category": g.category, "priority": g.priority,
                       "progress": g.progress, "success_criteria": g.success_criteria[:300],
                       "focus": bool(focus and g.id == focus.id)} for g in active[:6]],
        proposed_goals=[{"id": str(g.id), "title": g.title} for g in proposed[:5]],
        recent_cycles=[{"summary": c.summary[:300], "status": c.status} for c in recent],
        inbox=[{"from_agent_id": str(m.sender_agent_id), "content": m.content[:800], "thread_id": str(m.thread_id)} for m in inbox],
        open_capability_requests=list(open_reqs),
        available_capabilities=[{"id": d.id, "name": d.name} for d in caps.available_for(session, agent.id)],
        budget={"model_calls_left": max(b.max_model_calls - b.used_model_calls, 0) if b.max_model_calls else None,
                "capability_calls_left": max(b.max_tool_calls - b.used_tool_calls, 0) if b.max_tool_calls else None},
        relevant_memories=[{"kind": m.kind, "content": m.content[:500], "trust": m.trust} for m in mems],
    )


def _context_chars(brain: brain_service.Brain, profile: ModeProfile) -> int:
    # Rough budget: ~4 chars per token, leave room for output and instructions.
    return max(2000, (brain.provider.context_limit_tokens - profile.max_output_tokens - 900) * 3)


# ----------------------------------------------------------------------------- main entry


def execute_job(job_id: uuid.UUID, worker_id: str) -> str:
    """Run one leased cognitive-cycle job. Returns the final cycle status."""
    run: CycleRun
    with session_scope() as s:
        job = s.get(SchedulerJob, job_id)
        if job is None:
            return "missing"
        agent = get_agent(s, job.agent_id)
        run = CycleRun(job_id=job.id, agent_id=agent.id, worker_id=worker_id)
        if job.cancel_requested or agent.lifecycle_state not in (S.QUEUED.value, S.IDLE.value):
            queue.finish(s, job.id, JobStatus.CANCELLED, f"agent state {agent.lifecycle_state}")
            return CycleStatus.CANCELLED.value
        profile = resolve_mode(agent.performance_mode, agent.custom_limits)
        run.profile = profile
        goal_hint = uuid.UUID(job.payload["goal_id"]) if job.payload.get("goal_id") else None
        try:
            brain = brain_service.resolve_brain(s, agent)
        except (NoProviderError, PaidProviderBlockedError) as exc:
            queue.finish(s, job.id, JobStatus.FAILED, exc.message)
            _to_idle(s, agent, "no AI provider available")
            agent.schedule_status = ScheduleStatus.WAITING_RESOURCES.value
            record_event(s, "agent.cycle_blocked", agent_id=agent.id, severity=EventSeverity.WARNING,
                         payload={"reason": exc.message})
            return "blocked"
        if S(agent.lifecycle_state) is S.IDLE:
            transition_agent(s, agent, S.QUEUED, actor=TransitionActor.RUNTIME, reason="scheduled")
        transition_agent(s, agent, S.THINKING, actor=TransitionActor.RUNTIME, reason="cycle started")
        agent.schedule_status = ScheduleStatus.ACTIVE.value
        cycle = CognitiveCycle(agent_id=agent.id, job_id=job.id, mode=agent.performance_mode,
                               provider_name=brain.provider.name, model_name=brain.model, limits=profile.model_dump())
        s.add(cycle)
        s.flush()
        run.cycle_id = cycle.id
        record_event(s, "agent.cycle_started", agent_id=agent.id,
                     payload={"cycle_id": str(cycle.id), "mode": agent.performance_mode, "model": brain.model})

    try:
        status = _run_phases(run, goal_hint)
    except CancelledError as exc:
        _set_cancel_state(run.job_id, "abandoned_upstream_model_call"
                          if isinstance(exc, brain_service.UpstreamAbandonedError) else "stopped")
        status = _abort(run, CycleStatus.CANCELLED, exc.message, JobStatus.CANCELLED)
    except budget.BudgetExceededError as exc:
        status = _abort(run, CycleStatus.BUDGET_EXCEEDED, exc.message, JobStatus.COMPLETED,
                        schedule=ScheduleStatus.WAITING_RESOURCES)
    except ProviderError as exc:
        status = _fail(run, f"{exc.code}: {exc.message}")
    except Exception as exc:  # never leave an agent stuck in 'thinking'
        logger.exception("cycle_crashed")
        status = _fail(run, f"internal error: {type(exc).__name__}")
    return status


def _set_cancel_state(job_id: uuid.UUID, state: str) -> None:
    with session_scope() as s:
        job = s.get(SchedulerJob, job_id)
        if job is not None:
            job.cancel_state = state


def _persist_stats(cycle: CognitiveCycle, run: CycleRun) -> None:
    cycle.model_calls = run.stats.model_calls
    cycle.input_tokens = run.stats.input_tokens
    cycle.output_tokens = run.stats.output_tokens
    cycle.model_latency_ms = run.stats.latency_ms
    cycle.finished_at = utcnow()
    cycle.duration_ms = int((time.monotonic() - run.started) * 1000)


def _abort(run: CycleRun, status: CycleStatus, reason: str, job_status: JobStatus,
           schedule: ScheduleStatus | None = None) -> str:
    with session_scope() as s:
        cycle = s.get(CognitiveCycle, run.cycle_id)
        agent = s.get(Agent, run.agent_id)
        assert cycle is not None and agent is not None
        cycle.status, cycle.error = status.value, reason[:1000]
        cycle.summary = cycle.summary or f"Cycle stopped: {reason}"
        _persist_stats(cycle, run)
        budget.charge_runtime(s, agent.id, int(time.monotonic() - run.started))
        if agent.lifecycle_state not in (S.PAUSED.value, S.ARCHIVED.value):
            _to_idle(s, agent, reason[:200])
            agent.schedule_status = (schedule or ScheduleStatus.IDLE).value
            if status is CycleStatus.CANCELLED:
                agent.schedule_status = ScheduleStatus.INACTIVE.value if not agent.autonomy_enabled else ScheduleStatus.IDLE.value
        queue.finish(s, run.job_id, job_status, reason)
        if status is CycleStatus.BUDGET_EXCEEDED:
            memory.remember(s, agent.id, kind=MemoryKind.FAILURE, content=f"A cycle stopped because: {reason}",
                            source=f"cycle:{cycle.id}", importance=0.6, confidence=1.0, trust=MemoryTrust.SYSTEM_OBSERVED)
        record_event(s, "agent.cycle_stopped", agent_id=agent.id, severity=EventSeverity.WARNING,
                     payload={"cycle_id": str(cycle.id), "status": status.value, "reason": reason[:300]})
    return status.value


def _fail(run: CycleRun, reason: str) -> str:
    with session_scope() as s:
        cycle = s.get(CognitiveCycle, run.cycle_id)
        agent = s.get(Agent, run.agent_id)
        assert cycle is not None and agent is not None
        cycle.status, cycle.error = CycleStatus.FAILED.value, reason[:1000]
        cycle.summary = cycle.summary or f"Cycle failed: {reason}"
        _persist_stats(cycle, run)
        agent.cycles_failed += 1
        if S(agent.lifecycle_state) in (S.QUEUED, S.THINKING, S.EXECUTING, S.WAITING_FOR_APPROVAL):
            transition_agent(s, agent, S.FAILED, actor=TransitionActor.RUNTIME, reason=reason[:200])
            agent.schedule_status = ScheduleStatus.FAILED.value
        queue.finish(s, run.job_id, JobStatus.FAILED, reason)
        memory.remember(s, agent.id, kind=MemoryKind.FAILURE, content=f"Cognitive cycle failed: {reason}"[:1000],
                        source=f"cycle:{cycle.id}", importance=0.7, confidence=1.0, trust=MemoryTrust.SYSTEM_OBSERVED)
        record_event(s, "agent.cycle_failed", agent_id=agent.id, severity=EventSeverity.ERROR,
                     payload={"cycle_id": str(cycle.id), "error": reason[:300]})
    return CycleStatus.FAILED.value


def _run_phases(run: CycleRun, goal_hint: uuid.UUID | None) -> str:
    profile = run.profile
    assert profile is not None

    # 1-4. Observe, retrieve memories, identify objectives, evaluate capabilities.
    with session_scope() as s:
        agent = get_agent(s, run.agent_id)
        obs = _observe(s, run, agent, profile, goal_hint)
        cycle = s.get(CognitiveCycle, run.cycle_id)
        cycle.observation = obs.model_dump(mode="json")
        cycle.goal_id = run.goal_id
        defs = caps.available_for(s, agent.id)
        sys_prompt = prompts.system_prompt(_agent_dict(agent), obs.dna,
                                           "EVOLUTION MODE: focus on identifying your real limitations and proposing "
                                           "concrete, verifiable improvements." if profile.evolution_focus else "")
        brain = brain_service.resolve_brain(s, agent)
        max_chars = _context_chars(brain, profile)
    run.guard()

    # 5-6. Select a task and generate a structured plan.
    decide_msg = (
        f"{prompts.capability_list(defs)}\n\nCurrent situation:\n{prompts.data_block(obs.model_dump(mode='json'), max_chars)}\n\n"
        f"Choose the most valuable next step toward your focus goal (or, if you have no goal, propose one with "
        f"goal.create). Produce a short plan and at most {profile.max_operations} operations using ONLY the "
        f"capabilities listed above. If a step needs an ability that is NOT listed (for example web research or "
        f"image generation), set that step's capability to the missing capability's name (e.g. web.research) — "
        f"it will be recorded as a capability request. Use the goal id from the data for selected_goal_id. "
        f"{prompts.schema_hint(AgentDecision)}"
    )
    with session_scope() as s:
        brain = brain_service.resolve_brain(s, s.get(Agent, run.agent_id))
        decision = brain_service.generate_structured(
            s, brain, AgentDecision, [Message("system", sys_prompt), Message("user", decide_msg)],
            agent_id=run.agent_id, stats=run.stats, max_model_calls=profile.max_model_calls,
            max_tokens=profile.max_output_tokens, temperature=profile.temperature,
            validation_retries=profile.max_retries, cancel=run.check)
    run.guard()

    if profile.plan_review and run.stats.model_calls < profile.max_model_calls - 1:
        with session_scope() as s:
            brain = brain_service.resolve_brain(s, s.get(Agent, run.agent_id))
            review = brain_service.generate_structured(
                s, brain, PlanReview,
                [Message("system", sys_prompt),
                 Message("user", f"Critically review this plan for feasibility with the listed capabilities only."
                                 f"\n{prompts.capability_list(defs)}\nPlan:\n"
                                 f"{prompts.data_block(decision.plan.model_dump(mode='json'), 4000)}\n"
                                 f"{prompts.schema_hint(PlanReview)}")],
                agent_id=run.agent_id, stats=run.stats, max_model_calls=profile.max_model_calls,
                max_tokens=profile.max_output_tokens, temperature=0.1, validation_retries=0, cancel=run.check)
        if not review.plan_is_sound and review.revised_plan is not None:
            decision.plan = review.revised_plan
        decision_review = review.model_dump(mode="json")
    else:
        decision_review = None

    with session_scope() as s:
        agent = get_agent(s, run.agent_id)
        cycle = s.get(CognitiveCycle, run.cycle_id)
        goal_ids = {str(g.id) for g in goal_service.list_goals(s, agent.id)}
        if decision.selected_goal_id and decision.selected_goal_id in goal_ids:
            run.goal_id = uuid.UUID(decision.selected_goal_id)
        cycle.goal_id = run.goal_id
        cycle.decision = {**decision.model_dump(mode="json"), "plan_review": decision_review}
        cycle.summary = decision.summary
        if run.goal_id:
            goal_service.get_goal(s, agent.id, run.goal_id).latest_plan = decision.plan.model_dump(mode="json")
        _persist_stats(cycle, run)
        transition_agent(s, agent, S.EXECUTING, actor=TransitionActor.RUNTIME, reason="executing plan")
    run.guard()

    # 7. Execute authorized operations.
    results: list[TaskResult] = []
    with session_scope() as s:
        mode = s.get(Agent, run.agent_id).performance_mode
    ctx = caps.CapabilityContext(agent_id=run.agent_id, cycle_id=run.cycle_id, goal_id=run.goal_id, job_id=run.job_id,
                                 cancel=run.should_stop, mode=mode)
    for op in decision.operations[: profile.max_operations]:
        run.guard()
        with session_scope() as s:
            results.append(caps.execute(s, ctx, op.capability, op.arguments))
    skipped = len(decision.operations) - min(len(decision.operations), profile.max_operations)

    # System-observed findings (measured, not model claims).
    findings: list[Limitation] = []
    with session_scope() as s:
        agent = get_agent(s, run.agent_id)
        missing = {r.capability for r in results if r.error_code in ("unknown_capability", "unavailable")}
        from nemesis.capabilities import catalog as cap_catalog

        usable_ids = {d.id for d in caps.available_for(s, agent.id)}
        missing |= {st.capability for st in decision.plan.steps if st.capability and st.capability not in usable_ids}
        for name in sorted(missing):
            known = cap_catalog.resolve(s, name)
            reason = ("is not in the registry" if known is None else
                      "exists but is not available or not permitted for this agent")
            caps.record_capability_request(
                s, ctx, name, f"Capability '{name}' was required by the agent's plan but {reason}.",
                f"Needed for: {decision.plan.objective}"[:1000], run.goal_id)
            findings.append(Limitation(type=LimitationType.MISSING_TOOL, description=f"Capability '{name}' is not available",
                                       evidence=f"cycle {run.cycle_id}"))
        for r in results:
            if not r.ok and r.error_code == "permission_denied":
                findings.append(Limitation(type=LimitationType.MISSING_PERMISSION, description=f"Not permitted: {r.capability}",
                                           evidence=r.error or ""))
            elif not r.ok and r.error_code == "budget_exceeded":
                findings.append(Limitation(type=LimitationType.RESOURCE_LIMITATION, description=r.error or "budget",
                                           evidence=r.capability))
            elif not r.ok and r.error_code != "unknown_capability":
                findings.append(Limitation(type=LimitationType.FAILED_TASK, description=f"{r.capability} failed",
                                           evidence=(r.error or "")[:300]))
        if skipped:
            findings.append(Limitation(type=LimitationType.RESOURCE_LIMITATION,
                                       description=f"{skipped} planned operation(s) skipped by the mode's operation limit",
                                       evidence=f"max_operations={profile.max_operations}"))
        if run.stats.retries or run.stats.model_calls > (2 if profile.plan_review else 1):
            findings.append(Limitation(type=LimitationType.INVALID_OUTPUT, description="Model output needed retries",
                                       evidence=f"{run.stats.model_calls} model calls so far"))
        prev_fail = s.scalars(select(CognitiveCycle.operations).where(CognitiveCycle.agent_id == agent.id,
                                                                     CognitiveCycle.id != run.cycle_id)
                              .order_by(CognitiveCycle.started_at.desc()).limit(3)).all()
        prev_failed_caps = {o.get("capability") for ops in prev_fail for o in (ops or []) if not o.get("ok")}
        for r in results:
            if not r.ok and r.capability in prev_failed_caps:
                findings.append(Limitation(type=LimitationType.REPEATED_MISTAKE,
                                           description=f"{r.capability} failed again", evidence="also failed in a recent cycle"))
        cycle = s.get(CognitiveCycle, run.cycle_id)
        cycle.operations = [r.model_dump(mode="json") for r in results]
        cycle.operations_attempted = len(results)
        cycle.operations_succeeded = sum(r.ok for r in results)
        transition_agent(s, agent, S.THINKING, actor=TransitionActor.RUNTIME, reason="evaluating results")
    run.guard()

    # 8. Evaluate the result.
    eval_msg = (
        "Evaluate this cycle honestly. Base claims only on the operation results.\n"
        + prompts.data_block({"plan": decision.plan.model_dump(mode="json"),
                              "operation_results": [r.model_dump(mode="json") for r in results],
                              "system_findings": [f.model_dump(mode="json") for f in findings]}, 6000)
        + ("\nIn EVOLUTION mode include an improvement_proposal if you identified a real limitation."
           if profile.evolution_focus else "")
        + f"\n{prompts.schema_hint(AgentEvaluation)}"
    )
    with session_scope() as s:
        brain = brain_service.resolve_brain(s, s.get(Agent, run.agent_id))
        evaluation = brain_service.generate_structured(
            s, brain, AgentEvaluation, [Message("system", sys_prompt), Message("user", eval_msg)],
            agent_id=run.agent_id, stats=run.stats, max_model_calls=profile.max_model_calls,
            max_tokens=profile.max_output_tokens, temperature=0.2, validation_retries=profile.max_retries,
            cancel=run.check)

    # 9-10. Save outcomes and decide the next step.
    with session_scope() as s:
        agent = get_agent(s, run.agent_id)
        cycle = s.get(CognitiveCycle, run.cycle_id)
        ops_text = "; ".join(f"{r.capability}={'ok' if r.ok else 'failed'}" for r in results) or "no operations"
        memory.remember(s, agent.id, kind=MemoryKind.EPISODIC,
                        content=f"Cycle on '{decision.plan.objective}': {ops_text}. Outcome: {evaluation.outcome.value}.",
                        source=f"cycle:{cycle.id}", importance=0.5, confidence=1.0, trust=MemoryTrust.SYSTEM_OBSERVED)
        memory.remember(s, agent.id, kind=MemoryKind.GOAL, content=f"Plan: {decision.plan.objective} — "
                        + " / ".join(st.description for st in decision.plan.steps)[:800],
                        source=f"cycle:{cycle.id}", importance=0.5, confidence=decision.confidence,
                        trust=MemoryTrust.AGENT_CLAIM)
        for lesson in evaluation.lessons:
            memory.remember(s, agent.id, kind=MemoryKind.PROCEDURAL, content=lesson, source=f"cycle:{cycle.id}",
                            importance=0.5, confidence=min(decision.confidence, 0.6), trust=MemoryTrust.AGENT_CLAIM)
        for r in results:
            if not r.ok:
                memory.remember(s, agent.id, kind=MemoryKind.FAILURE,
                                content=f"Operation {r.capability} failed: {r.error}"[:1000], source=f"cycle:{cycle.id}",
                                importance=0.6, confidence=1.0, trust=MemoryTrust.SYSTEM_OBSERVED)
        if evaluation.outcome is Outcome.FAILURE:
            memory.remember(s, agent.id, kind=MemoryKind.FAILURE, content=f"Unsuccessful approach: {evaluation.summary}",
                            source=f"cycle:{cycle.id}", importance=0.6, confidence=0.6, trust=MemoryTrust.AGENT_CLAIM)
        if evaluation.improvement_proposal is not None:
            caps.record_improvement(s, ctx, evaluation.improvement_proposal)
        if run.goal_id:
            goal = goal_service.get_goal(s, agent.id, run.goal_id)
            if evaluation.goal_progress is not None and goal.status == GoalStatus.ACTIVE.value:
                goal.progress = max(goal.progress, min(evaluation.goal_progress, 99))
            if evaluation.goal_completed and goal.status == GoalStatus.ACTIVE.value:
                goal_service.set_status(s, goal, GoalStatus.COMPLETED.value, reason="completed per agent self-evaluation")
        cycle.evaluation = {**evaluation.model_dump(mode="json"),
                            "system_findings": [f.model_dump(mode="json") for f in findings]}
        cycle.summary = f"{decision.summary} → {evaluation.summary}"[:2000]
        cycle.status = CycleStatus.COMPLETED.value
        _persist_stats(cycle, run)
        budget.charge_runtime(s, agent.id, int(time.monotonic() - run.started))
        agent.cycles_completed += 1
        transition_agent(s, agent, S.COMPLETED, actor=TransitionActor.RUNTIME, reason="cycle completed")
        transition_agent(s, agent, S.IDLE, actor=TransitionActor.RUNTIME, reason="awaiting next cycle")
        if evaluation.next_step is NextStep.WAIT_FOR_OWNER:
            agent.next_run_at = None
            agent.schedule_status = ScheduleStatus.WAITING_AUTHORIZATION.value
        elif agent.autonomy_enabled:
            from nemesis.genesis.service import schedule_next

            schedule_next(agent)
        else:
            agent.schedule_status = ScheduleStatus.INACTIVE.value
        queue.finish(s, run.job_id, JobStatus.COMPLETED)
        record_event(s, "agent.cycle_completed", agent_id=agent.id,
                     payload={"cycle_id": str(cycle.id), "outcome": evaluation.outcome.value,
                              "model_calls": cycle.model_calls, "operations": cycle.operations_attempted,
                              "duration_ms": cycle.duration_ms})
    return CycleStatus.COMPLETED.value
