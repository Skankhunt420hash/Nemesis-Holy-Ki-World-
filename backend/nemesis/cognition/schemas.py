"""Validated schemas for the cognitive engine.

Model-produced schemas (AgentDecision, AgentEvaluation, ChatReply) are
*untrusted input*: they are validated here, and their only effect is through
registered, permission-checked capabilities scoped to the agent itself.
``rationale`` fields hold a short, user-facing justification — never the
model's private chain-of-thought.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from nemesis.domain.enums import GoalCategory



def Bounded(max_length: int, min_length: int = 0) -> Any:  # noqa: N802 - type factory
    """Model-produced string: over-long text is truncated (and marked) rather
    than rejected, because the length limit is not sent to grammar engines."""

    def cut(value: Any) -> Any:
        if isinstance(value, str):
            value = value.strip()
            if len(value) > max_length:
                return value[: max_length - 1] + "…"
        return value

    return Annotated[str, BeforeValidator(cut),
                     StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)]


Short = Bounded(300)
Text = Bounded(1200)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore")


# ----------------------------------------------------------------- system-built


class AgentObservation(BaseModel):
    """What the agent observes at the start of a cycle (built from real DB state)."""

    agent: dict[str, Any]
    dna: dict[str, Any] | None
    location: dict[str, Any]
    active_goals: list[dict[str, Any]]
    proposed_goals: list[dict[str, Any]]
    recent_cycles: list[dict[str, Any]]
    inbox: list[dict[str, Any]]
    open_capability_requests: list[str]
    available_capabilities: list[dict[str, Any]]
    budget: dict[str, Any]
    relevant_memories: list[dict[str, Any]]


class TaskResult(BaseModel):
    capability: str
    ok: bool
    output: Any = None
    error: str | None = None
    error_code: str | None = None
    duration_ms: int = 0
    execution_id: str | None = None
    status: str | None = None  # broker execution status (succeeded, failed, denied, ...)


class AgentEvent(BaseModel):
    type: str
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)


# ----------------------------------------------------------------- model-produced


class AgentGoal(_Strict):
    title: Bounded(200, 3)
    description: Text = ""
    category: GoalCategory
    priority: int = Field(default=5, ge=1, le=10)
    success_criteria: Text = ""


class PlanStep(_Strict):
    description: Short
    capability: Short | None = None
    expected_outcome: Short = ""


class AgentPlan(_Strict):
    objective: Short
    steps: list[PlanStep] = Field(min_length=1, max_length=8)
    success_criteria: Short = ""


class OperationCall(_Strict):
    capability: Bounded(80)
    arguments: dict[str, Any] = Field(default_factory=dict)


class AgentDecision(_Strict):
    summary: Short
    selected_goal_id: Short | None = None
    rationale: Short = ""
    plan: AgentPlan
    operations: list[OperationCall] = Field(default_factory=list, max_length=8)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class LimitationType(StrEnum):
    MISSING_KNOWLEDGE = "missing_knowledge"
    MISSING_TOOL = "missing_tool"
    FAILED_TASK = "failed_task"
    INVALID_OUTPUT = "invalid_output"
    REPEATED_MISTAKE = "repeated_mistake"
    RESOURCE_LIMITATION = "resource_limitation"
    PLANNING_ERROR = "planning_error"
    UNCERTAIN_CONCLUSION = "uncertain_conclusion"
    MISSING_PERMISSION = "missing_permission"


class Limitation(_Strict):
    type: LimitationType
    description: Short
    evidence: Short = ""


class CapabilityRequestSpec(_Strict):
    capability_name: Bounded(160, 2)
    description: Text = ""
    justification: Text = ""


class ImprovementProposalSpec(_Strict):
    limitation_type: LimitationType
    limitation: Text
    evidence: list[Short] = Field(default_factory=list, max_length=6)
    proposed_improvement: Text
    required_capabilities: list[Short] = Field(default_factory=list, max_length=8)
    expected_benefit: Text = ""
    required_resources: Text = ""
    risks: Text = ""
    validation_criteria: list[Short] = Field(default_factory=list, max_length=6)


class Outcome(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILURE = "failure"


class NextStep(StrEnum):
    CONTINUE = "continue"
    IDLE = "idle"
    WAIT_FOR_OWNER = "wait_for_owner"


class AgentEvaluation(_Strict):
    outcome: Outcome
    summary: Short
    goal_progress: int | None = Field(default=None, ge=0, le=100)
    goal_completed: bool = False
    lessons: list[Short] = Field(default_factory=list, max_length=5)
    limitations: list[Limitation] = Field(default_factory=list, max_length=6)
    improvement_proposal: ImprovementProposalSpec | None = None
    next_step: NextStep = NextStep.IDLE


class PlanReview(_Strict):
    """DEEP THINKING mode: an extra validation pass over the plan."""

    plan_is_sound: bool
    issues: list[Short] = Field(default_factory=list, max_length=5)
    revised_plan: AgentPlan | None = None


class TaskProposal(_Strict):
    title: Bounded(200, 3)
    description: Text = ""


class ChatReply(_Strict):
    reply: Bounded(4000, 1)
    task_proposals: list[TaskProposal] = Field(default_factory=list, max_length=3)
