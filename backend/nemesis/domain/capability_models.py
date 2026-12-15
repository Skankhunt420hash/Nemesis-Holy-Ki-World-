"""Phase 03 — Universal Capability Engine models.

Capability catalogue and executions, autonomy policies, owner authorizations,
artifacts, workspaces, research, Tool Forge, capability acquisition, skills,
external integrations, model routing and benchmarks.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from nemesis.domain.base import Base, CreatedAt, JSONList, Timestamps, UUIDPrimaryKey
from nemesis.domain.enums import (
    AcquisitionStatus,
    ArtifactKind,
    AuthorizationStatus,
    AutonomyProfile,
    CapabilityAvailability,
    ExecutionStatus,
    ForgeKind,
    ForgeStatus,
    IntegrationKind,
    ModelTaskKind,
    ResearchStatus,
    SkillKind,
    VerificationStatus,
)

__all__ = [
    "AcquisitionProject",
    "AgentSkill",
    "Artifact",
    "AuthorizationRequest",
    "AutonomyPolicy",
    "CapabilityDefinitionRecord",
    "CapabilityExecution",
    "ForgeProject",
    "ForgeVersion",
    "Integration",
    "MediaJob",
    "ModelAssignment",
    "ModelBenchmarkRun",
    "ResearchTask",
    "Skill",
    "SkillVersion",
    "Workspace",
]


def _check(column: str, enum: type) -> CheckConstraint:
    values = ", ".join(f"'{m.value}'" for m in enum)  # type: ignore[attr-defined]
    return CheckConstraint(f"{column} IN ({values})", name=f"{column}_valid")


class CapabilityDefinitionRecord(Timestamps, Base):
    """Persistent catalogue entry for every capability (built-in, forged or connector)."""

    __tablename__ = "capability_definitions"
    __table_args__ = (_check("availability", CapabilityAvailability),)

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    input_schema: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    output_schema: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    adapter: Mapped[str] = mapped_column(String(200), nullable=False)
    required_permissions: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    dependencies: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    resource_requirements: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    estimated_cost: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    supports_cancellation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unvalidated")
    trust_status: Mapped[str] = mapped_column(String(32), nullable=False, default="untrusted")
    availability: Mapped[str] = mapped_column(String(32), nullable=False, default=CapabilityAvailability.UNAVAILABLE.value)
    availability_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    license: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    provenance: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    installation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="builtin")
    owner: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    compatibility: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="low")
    requires_network: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_sandbox: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_owner_authorization: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_paid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="builtin")
    forge_project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("forge_projects.id", ondelete="SET NULL"))
    admin_suspended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))


class CapabilityExecution(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "capability_executions"
    __table_args__ = (_check("status", ExecutionStatus), Index("ix_capability_executions_agent_created", "agent_id", "created_at"))

    capability_key: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    capability_version: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"))
    cycle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cognitive_cycles.id", ondelete="SET NULL"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scheduler_jobs.id", ondelete="SET NULL"))
    actor: Mapped[str] = mapped_column(String(16), nullable=False, default="agent")
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=ExecutionStatus.RUNNING.value)
    arguments: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    output: Mapped[dict[str, Any] | None] = mapped_column()
    error_code: Mapped[str | None] = mapped_column(String(60))
    error: Mapped[str | None] = mapped_column(String(1000))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    sandbox: Mapped[str | None] = mapped_column(String(60))
    artifact_ids: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    resource_usage: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AutonomyPolicy(UUIDPrimaryKey, Timestamps, Base):
    """Permission template. Agents can never edit policies (owner/admin API only)."""

    __tablename__ = "autonomy_policies"
    __table_args__ = (_check("profile", AutonomyProfile),)

    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    profile: Mapped[str] = mapped_column(String(24), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    allowed_permissions: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    denied_capabilities: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    auto_activate_goal_categories: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    max_executions_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    max_research_runs_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    max_sandbox_seconds_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=900)
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class AuthorizationRequest(UUIDPrimaryKey, Timestamps, Base):
    """A restricted action an agent wants to perform; the owner decides."""

    __tablename__ = "authorization_requests"
    __table_args__ = (_check("status", AuthorizationStatus),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    capability_key: Mapped[str] = mapped_column(String(120), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    restricted_scope: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=AuthorizationStatus.PENDING.value)
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    execution_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("capability_executions.id", ondelete="SET NULL"))


class Artifact(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "artifacts"
    __table_args__ = (_check("kind", ArtifactKind), Index("ix_artifacts_agent_created", "agent_id", "created_at"))

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False, default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_ref: Mapped[str] = mapped_column(String(300), nullable=False)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    creator_type: Mapped[str] = mapped_column(String(16), nullable=False, default="system")
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    project_type: Mapped[str | None] = mapped_column(String(40))
    project_id: Mapped[str | None] = mapped_column(String(64), index=True)
    provenance: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unvalidated")
    license: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    access: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    meta: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Workspace(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "workspaces"
    __table_args__ = (UniqueConstraint("agent_id", "slug", name="uq_workspaces_agent_slug"),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(String(40), nullable=False, default="agent")
    storage_ref: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    quota_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    used_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResearchTask(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "research_tasks"
    __table_args__ = (_check("status", ResearchStatus),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ResearchStatus.QUEUED.value)
    budget: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    plan: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    sources: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    findings: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    conflicts: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    follow_up: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    steps: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    stats: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    report_artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifacts.id", ondelete="SET NULL"))
    acquisition_project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acquisition_projects.id", ondelete="SET NULL"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scheduler_jobs.id", ondelete="SET NULL"))
    cycle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cognitive_cycles.id", ondelete="SET NULL"))
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    error: Mapped[str | None] = mapped_column(String(1000))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ForgeProject(UUIDPrimaryKey, Timestamps, Base):
    """Tool Forge / Connector Builder project."""

    __tablename__ = "forge_projects"
    __table_args__ = (_check("kind", ForgeKind), _check("status", ForgeStatus))

    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), index=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ForgeStatus.DRAFT.value)
    input_schema: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    output_schema: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    test_cases: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    test_cases_author: Mapped[str] = mapped_column(String(40), nullable=False, default="owner")
    spec: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    active_version: Mapped[int | None] = mapped_column(Integer)
    capability_key: Mapped[str | None] = mapped_column(String(120))
    acquisition_project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("acquisition_projects.id", ondelete="SET NULL"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    history: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)


class ForgeVersion(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "forge_versions"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_forge_versions_project_version"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("forge_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_code: Mapped[str] = mapped_column(Text, nullable=False)
    test_code: Mapped[str] = mapped_column(Text, nullable=False, default="")
    generation_method: Mapped[str] = mapped_column(String(32), nullable=False)  # model | owner | model_repair
    generated_by: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="untested")  # untested|passed|failed|rejected
    static_check: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    test_report: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")


class AcquisitionProject(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "acquisition_projects"
    __table_args__ = (
        _check("status", AcquisitionStatus),
        # One open acquisition project per requirement (duplicate prevention).
        Index("uq_acquisition_open_per_capability", "normalized_name", unique=True,
              postgresql_where=text("status NOT IN ('failed', 'rejected', 'evaluated')"),
              sqlite_where=text("status NOT IN ('failed', 'rejected', 'evaluated')")),
    )

    capability_name: Mapped[str] = mapped_column(String(160), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=AcquisitionStatus.MISSING.value)
    lead_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), index=True)
    collaborator_agent_ids: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    capability_request_ids: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    improvement_proposal_ids: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    research_task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("research_tasks.id", ondelete="SET NULL", use_alter=True))
    proposal: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    proposal_artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifacts.id", ondelete="SET NULL"))
    selected_technology: Mapped[str | None] = mapped_column(String(200))
    forge_project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("forge_projects.id", ondelete="SET NULL", use_alter=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    failed_approaches: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    history: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    evaluation: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)


class Skill(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "skills"
    __table_args__ = (_check("kind", SkillKind),)

    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")  # draft|validated|disabled
    trust: Mapped[str] = mapped_column(String(16), nullable=False, default="untrusted")
    author: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    license: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    access: Mapped[str] = mapped_column(String(16), nullable=False, default="private")  # private|shared
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class SkillVersion(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("skill_id", "version", name="uq_skill_versions_skill_version"),)

    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    required_capabilities: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    workflow: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    resource_requirements: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    validation: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    change_note: Mapped[str] = mapped_column(String(500), nullable=False, default="")


class AgentSkill(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "agent_skills"
    __table_args__ = (UniqueConstraint("agent_id", "skill_id", name="uq_agent_skills_agent_skill"),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), nullable=False)
    pinned_version: Mapped[int | None] = mapped_column(Integer)
    assigned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Integration(UUIDPrimaryKey, Timestamps, Base):
    """External service endpoint (OpenHands, OpenClaw, ComfyUI, SearXNG). Secrets
    are never stored: ``api_key_env`` names a server environment variable."""

    __tablename__ = "integrations"
    __table_args__ = (_check("kind", IntegrationKind), _check("verification_status", VerificationStatus))

    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    api_key_env: Mapped[str | None] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    verification_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default=VerificationStatus.IMPLEMENTED_NOT_LIVE_VERIFIED.value)
    version_info: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    compatibility: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    config: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=30.0)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    last_latency_ms: Mapped[int | None] = mapped_column(Integer)


class MediaJob(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "media_jobs"

    integration_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("integrations.id", ondelete="CASCADE"), nullable=False)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), index=True)
    workflow: Mapped[str] = mapped_column(String(80), nullable=False)
    remote_id: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="submitted")
    inputs: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    artifact_ids: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(String(1000))


class ModelAssignment(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "model_assignments"
    __table_args__ = (
        _check("task_kind", ModelTaskKind),
        UniqueConstraint("task_kind", "agent_id", "provider_id", "model", name="uq_model_assignments_route"),
    )

    task_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ai_providers.id", ondelete="CASCADE"), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ModelBenchmarkRun(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "model_benchmark_runs"

    provider_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ai_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    suite_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    results: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    metrics: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(String(1000))
    run_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
