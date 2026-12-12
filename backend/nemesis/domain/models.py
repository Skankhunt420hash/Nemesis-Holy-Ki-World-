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
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from nemesis.domain.base import BigIntPK, Base, CreatedAt, Timestamps, UUIDPrimaryKey
from nemesis.domain.enums import (
    AgentLifecycleState,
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
    "Agent",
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
    __table_args__ = (_enum_check("lifecycle_state", AgentLifecycleState),)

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
    # EXTENSION: model routing profile, performance mode, sandbox reference (Phase 2-4).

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


class AgentMemory(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "agent_memories"
    __table_args__ = (_enum_check("kind", MemoryKind),)

    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", nullable=False, default=dict)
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
