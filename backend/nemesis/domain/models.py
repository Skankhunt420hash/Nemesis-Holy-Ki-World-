"""Foundation domain models.

Only the fields required for a clean foundation are defined. Extension points
for later phases are marked with ``# EXTENSION:`` comments.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Float,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from nemesis.core.time import utcnow
from nemesis.domain.base import BigIntPK, Base, CreatedAt, JSONList, Timestamps, UUIDPrimaryKey
from nemesis.domain.enums import (
    AgentLifecycleState,
    CycleStatus,
    GoalCategory,
    GoalStatus,
    JobSource,
    JobStatus,
    MemoryTrust,
    MessageStatus,
    PerformanceMode,
    ProposalStatus,
    ProviderKind,
    ProviderStatus,
    RequestStatus,
    ScheduleStatus,
    BudgetScope,
    CapabilityStatus,
    CompanyStatus,
    ExperimentStatus,
    GovernmentType,
    MachineStatus,
    MemoryKind,
    PortalStatus,
    ProductStatus,
    TaskStatus,
    UserRole,
    WorldStatus,
)

__all__ = [
    "AIProvider",
    "Agent",
    "AgentDNA",
    "AgentGoal",
    "AgentMessage",
    "AgentMigration",
    "CapabilityRequest",
    "CognitiveCycle",
    "Conversation",
    "ConversationMessage",
    "ImprovementProposal",
    "SchedulerJob",
    "SystemSetting",
    "AgentCapability",
    "AgentIdentity",
    "AgentMemory",
    "AgentStateTransition",
    "AgentTask",
    "AuditLog",
    "AuthSession",
    "Base",
    "Civilization",
    "Company",
    "Dimension",
    "Experiment",
    "Kingdom",
    "LaboratoryMachine",
    "PortalConnection",
    "Product",
    "ResourceBudget",
    "SocialPost",
    "SystemEvent",
    "User",
    "World",
]


def _enum_check(column: str, enum: type) -> CheckConstraint:
    values = ", ".join(f"'{member.value}'" for member in enum)  # type: ignore[attr-defined]
    return CheckConstraint(f"{column} IN ({values})", name=f"{column}_valid")


# --------------------------------------------------------------------------- users


class User(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (_enum_check("role", UserRole),)

    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default=UserRole.VIEWER.value)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthSession(UUIDPrimaryKey, CreatedAt, Base):
    """Server-side session. Only an HMAC of the bearer token is stored."""

    __tablename__ = "auth_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship()


# --------------------------------------------------------------------------- worlds


class World(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "worlds"
    __table_args__ = (_enum_check("status", WorldStatus),)

    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=WorldStatus.DRAFT.value)
    # Validated by nemesis.worlds.schemas.WorldConfig before persisting.
    config: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    is_dev_fixture: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # EXTENSION: terrain/blueprint storage, simulation clock, snapshots (Phase 13/16/17).

    dimensions: Mapped[list[Dimension]] = relationship(
        back_populates="world", cascade="all, delete-orphan", order_by="Dimension.created_at"
    )


class Dimension(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "dimensions"
    __table_args__ = (UniqueConstraint("designation", name="uq_dimensions_designation"),)

    world_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    designation: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Customizable dimensional coordinates: {"x": float, "y": float, "z": float, "w": float}
    coordinates: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    config: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    # EXTENSION: population, resource and government aggregates (Phase 9-11, 17).

    world: Mapped[World] = relationship(back_populates="dimensions")


class PortalConnection(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "portal_connections"
    __table_args__ = (
        CheckConstraint("source_world_id <> target_world_id", name="distinct_worlds"),
        UniqueConstraint("source_world_id", "target_world_id", name="uq_portal_connections_pair"),
        _enum_check("status", PortalStatus),
    )

    source_world_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_world_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    bidirectional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=PortalStatus.ACTIVE.value)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # EXTENSION: anchor positions inside the 3D worlds, travel rules (Phase 18).


# --------------------------------------------------------------------------- agents


class Agent(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "agents"
    __table_args__ = (
        _enum_check("lifecycle_state", AgentLifecycleState),
        _enum_check("performance_mode", PerformanceMode),
        _enum_check("schedule_status", ScheduleStatus),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Species is a presentation attribute: an intelligent cow-shaped agent has
    # the same capabilities as any other intelligent agent.
    species: Mapped[str] = mapped_column(String(64), nullable=False, default="humanoid")
    is_intelligent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    lifecycle_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=AgentLifecycleState.CREATED.value, index=True
    )
    home_world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    # --- Phase 02: Genesis Engine
    name_generated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dimension_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dimensions.id", ondelete="SET NULL"), index=True
    )
    civilization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("civilizations.id", ondelete="SET NULL"))
    # Logical workspace identifier. Phase 02 grants NO filesystem or shell access.
    workspace_ref: Mapped[str | None] = mapped_column(String(80))
    specialization: Mapped[str] = mapped_column(String(120), nullable=False, default="generalist")
    potential_specializations: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    provider_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ai_providers.id", ondelete="SET NULL"))
    model_name: Mapped[str | None] = mapped_column(String(200))
    performance_mode: Mapped[str] = mapped_column(String(16), nullable=False, default=PerformanceMode.ECO.value)
    custom_limits: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    memory_config: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    # Autonomous execution is disabled until the owner enables it.
    autonomy_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Phase 03: permission template for autonomous capability use (NULL = no policy:
    # only explicit capability grants apply). Agents can never change this.
    autonomy_policy_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("autonomy_policies.id", ondelete="SET NULL"), index=True)
    autonomy_interval_seconds: Mapped[int | None] = mapped_column(Integer)
    schedule_status: Mapped[str] = mapped_column(String(32), nullable=False, default=ScheduleStatus.INACTIVE.value)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    parent_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), index=True)
    generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Presentation metadata for the future 3D world (never drives agent state).
    position: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    cycles_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cycles_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    identity: Mapped[AgentIdentity | None] = relationship(
        back_populates="agent", uselist=False, cascade="all, delete-orphan"
    )


class AgentIdentity(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "agent_identities"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agents.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    personality: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    appearance: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    biography: Mapped[str] = mapped_column(Text, nullable=False, default="")
    communication_style: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    interests: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    motivations: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)

    agent: Mapped[Agent] = relationship(back_populates="identity")


class AgentStateTransition(CreatedAt, Base):
    """Persistent record of every lifecycle transition."""

    __tablename__ = "agent_state_transitions"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    from_state: Mapped[str | None] = mapped_column(String(32))
    to_state: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)  # user | runtime | system
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AgentCapability(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "agent_capabilities"
    __table_args__ = (
        UniqueConstraint("agent_id", "capability_key", name="uq_agent_capabilities_agent_key"),
        _enum_check("status", CapabilityStatus),
    )

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    capability_key: Mapped[str] = mapped_column(String(120), nullable=False)
    capability_version: Mapped[str] = mapped_column(String(32), nullable=False, default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=CapabilityStatus.REQUESTED.value)
    granted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AgentMemory(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "agent_memories"
    __table_args__ = (
        _enum_check("kind", MemoryKind),
        _enum_check("trust", MemoryTrust),
        CheckConstraint("importance >= 0 AND importance <= 1", name="importance_range"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        UniqueConstraint("agent_id", "content_hash", name="uq_agent_memories_agent_hash"),
    )

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", nullable=False, default=dict)
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    trust: Mapped[str] = mapped_column(String(20), nullable=False, default=MemoryTrust.AGENT_CLAIM.value)
    # Normalised content hash for duplicate detection (per agent).
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # Confidential memories are never transferred to clones or other agents.
    confidential: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    access_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # EXTENSION: embedding vector column (pgvector) for semantic retrieval.


class AgentTask(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "agent_tasks"
    __table_args__ = (_enum_check("status", TaskStatus),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_tasks.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=TaskStatus.PENDING.value)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Only real, verifiable results may be stored here.
    result: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    goal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_goals.id", ondelete="SET NULL"), index=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    proposed_by: Mapped[str] = mapped_column(String(16), nullable=False, default="owner")  # owner | agent
    cycle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cognitive_cycles.id", ondelete="SET NULL"))


# --------------------------------------------------------------------------- civilization


class Civilization(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "civilizations"

    dimension_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dimensions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    dominant_species: Mapped[str] = mapped_column(String(64), nullable=False, default="humanoid")
    population: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    technology_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Kingdom(UUIDPrimaryKey, Timestamps, Base):
    """A *fictional* political entity. Simulated authority never maps to
    software permissions."""

    __tablename__ = "kingdoms"
    __table_args__ = (_enum_check("government_type", GovernmentType),)

    civilization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("civilizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    government_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=GovernmentType.ELECTED_MONARCHY.value
    )
    ruler_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))


# --------------------------------------------------------------------------- business


class Company(UUIDPrimaryKey, Timestamps, Base):
    """A *simulated* company. Never a real legal entity."""

    __tablename__ = "companies"
    __table_args__ = (
        _enum_check("status", CompanyStatus),
        CheckConstraint("is_simulated = true", name="always_simulated"),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=CompanyStatus.CONCEPT.value)
    ceo_agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"))
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Product(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "products"
    __table_args__ = (_enum_check("status", ProductStatus),)

    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False, default="software")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=ProductStatus.CONCEPT.value)
    # EXTENSION: build artifacts, license/dependency manifests, QA reports (Phase 6).


# --------------------------------------------------------------------------- laboratory


class LaboratoryMachine(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "laboratory_machines"
    __table_args__ = (_enum_check("status", MachineStatus),)

    key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=MachineStatus.PLANNED.value)
    # Machines must map to a real backend capability before becoming operational.
    backend_capability_key: Mapped[str | None] = mapped_column(String(120))


class Experiment(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "experiments"
    __table_args__ = (_enum_check("status", ExperimentStatus),)

    machine_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("laboratory_machines.id", ondelete="SET NULL"))
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ExperimentStatus.PROPOSED.value)
    result: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)


# --------------------------------------------------------------------------- social


class SocialPost(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "social_posts"

    author_agent_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # Posts about completed work must reference a real artifact, e.g.
    # {"type": "agent_task", "id": "..."}.
    work_reference: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)


# --------------------------------------------------------------------------- system


class SystemEvent(CreatedAt, Base):
    __tablename__ = "system_events"
    __table_args__ = (Index("ix_system_events_type_created", "event_type", "created_at"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    world_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column()
    payload: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)


class AuditLog(CreatedAt, Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)  # user | agent | system | anonymous
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column()
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)  # success | denied | error
    target_type: Mapped[str | None] = mapped_column(String(64))
    target_id: Mapped[str | None] = mapped_column(String(64))
    client_ip: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)


class ResourceBudget(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "resource_budgets"
    __table_args__ = (
        UniqueConstraint("scope_type", "scope_id", name="uq_resource_budgets_scope"),
        _enum_check("scope_type", BudgetScope),
    )

    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[uuid.UUID | None] = mapped_column()
    max_llm_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_runtime_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_cost_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_llm_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_runtime_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_cost_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Paid services are disabled unless explicitly authorized per scope AND globally.
    paid_services_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Usage counters reset when the period (seconds) has elapsed; 0 = never reset.
    period_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=86_400)
    period_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


# =========================================================================== Phase 02


class SystemSetting(Base):
    """Key/value runtime settings changed by the owner (e.g. scheduler switches)."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AIProvider(UUIDPrimaryKey, Timestamps, Base):
    """An inference endpoint. Secrets are NEVER stored here: ``api_key_env``
    names an environment variable that holds the key on the server."""

    __tablename__ = "ai_providers"
    __table_args__ = (_enum_check("kind", ProviderKind), _enum_check("status", ProviderStatus))

    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    api_key_env: Mapped[str | None] = mapped_column(String(120))
    default_model: Mapped[str | None] = mapped_column(String(200))
    is_paid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=120.0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    context_limit_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=8192)
    structured_output: Mapped[str] = mapped_column(String(24), nullable=False, default="json_schema")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ProviderStatus.UNKNOWN.value)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    last_latency_ms: Mapped[int | None] = mapped_column(Integer)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    discovered_models: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    total_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Phase 03: cost classification (unknown pricing is never treated as free),
    # tested model capabilities and rate-limit tracking.
    cost_class: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    capability_metadata: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    rate_limited_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentDNA(UUIDPrimaryKey, CreatedAt, Base):
    """Versioned digital DNA: configurable identity and behavioural preferences.
    Not biological DNA and never a measure of intelligence."""

    __tablename__ = "agent_dna"
    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_dna_agent_version"),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1")
    traits: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    change_note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="genesis")  # genesis|edit|import|clone
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AgentGoal(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "agent_goals"
    __table_args__ = (
        _enum_check("status", GoalStatus),
        _enum_check("category", GoalCategory),
        CheckConstraint("progress >= 0 AND progress <= 100", name="progress_range"),
    )

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_goal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_goals.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=GoalStatus.ACTIVE.value)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="owner")  # owner | agent | clone
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    success_criteria: Mapped[str] = mapped_column(Text, nullable=False, default="")
    latest_plan: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    status_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SchedulerJob(UUIDPrimaryKey, Timestamps, Base):
    """Persistent, lease-based execution queue."""

    __tablename__ = "scheduler_jobs"
    __table_args__ = (
        _enum_check("status", JobStatus),
        _enum_check("source", JobSource),
        # At most one open job per agent: duplicate-execution protection.
        Index(
            "uq_scheduler_jobs_one_open_per_agent",
            "agent_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
            sqlite_where=text("status IN ('queued', 'running')"),
        ),
        Index("ix_scheduler_jobs_status_available", "status", "available_at"),
    )

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="cognitive_cycle")
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=JobStatus.QUEUED.value)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    lease_owner: Mapped[str | None] = mapped_column(String(120))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Phase 03: visible cancellation progress, e.g. "pending_upstream_model_call".
    cancel_state: Mapped[str | None] = mapped_column(String(40))
    payload: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(String(1000))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CognitiveCycle(UUIDPrimaryKey, Timestamps, Base):
    """One bounded observe → plan → act → evaluate cycle with measured metrics."""

    __tablename__ = "cognitive_cycles"
    __table_args__ = (_enum_check("status", CycleStatus), _enum_check("mode", PerformanceMode))

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scheduler_jobs.id", ondelete="SET NULL"))
    goal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_goals.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=CycleStatus.RUNNING.value)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_name: Mapped[str | None] = mapped_column(String(80))
    model_name: Mapped[str | None] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    model_latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    operations_attempted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    operations_succeeded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    limits: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    observation: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    decision: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    operations: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    evaluation: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    error: Mapped[str | None] = mapped_column(String(1000))


class Conversation(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "conversations"

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="Conversation")


class ConversationMessage(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "conversation_messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # owner | agent | system
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ok")  # ok | error
    model_name: Mapped[str | None] = mapped_column(String(200))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    structured: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)


class AgentMessage(UUIDPrimaryKey, CreatedAt, Base):
    """Internal agent-to-agent message. Never external email or social media."""

    __tablename__ = "agent_messages"
    __table_args__ = (
        _enum_check("status", MessageStatus),
        CheckConstraint("sender_agent_id <> recipient_agent_id", name="distinct_agents"),
    )

    sender_agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    recipient_agent_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    thread_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_tasks.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=MessageStatus.QUEUED.value)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cycle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cognitive_cycles.id", ondelete="SET NULL"))


class CapabilityRequest(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "capability_requests"
    __table_args__ = (_enum_check("status", RequestStatus),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    goal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_goals.id", ondelete="SET NULL"))
    cycle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cognitive_cycles.id", ondelete="SET NULL"))
    capability_name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    justification: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=RequestStatus.OPEN.value)


class ImprovementProposal(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "improvement_proposals"
    __table_args__ = (_enum_check("status", ProposalStatus),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    cycle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cognitive_cycles.id", ondelete="SET NULL"))
    limitation_type: Mapped[str] = mapped_column(String(40), nullable=False)
    limitation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    proposed_improvement: Mapped[str] = mapped_column(Text, nullable=False)
    required_capabilities: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    expected_benefit: Mapped[str] = mapped_column(Text, nullable=False, default="")
    required_resources: Mapped[str] = mapped_column(Text, nullable=False, default="")
    risks: Mapped[str] = mapped_column(Text, nullable=False, default="")
    validation_criteria: Mapped[list[Any]] = mapped_column(JSONList, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ProposalStatus.PROPOSED.value)


class AgentMigration(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "agent_migrations"

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    from_world_id: Mapped[uuid.UUID | None] = mapped_column()
    from_dimension_id: Mapped[uuid.UUID | None] = mapped_column()
    to_world_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False)
    to_dimension_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dimensions.id", ondelete="CASCADE"), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# Phase 03 models live in their own module; importing it registers them on Base.metadata.
from nemesis.domain.capability_models import *  # noqa: E402,F401,F403
