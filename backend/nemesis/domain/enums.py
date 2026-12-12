"""Domain enumerations (stored as strings for forward compatibility)."""

from enum import StrEnum


class UserRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class AgentLifecycleState(StrEnum):
    CREATED = "created"
    IDLE = "idle"
    QUEUED = "queued"
    THINKING = "thinking"
    EXECUTING = "executing"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    PAUSED = "paused"
    FAILED = "failed"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class CapabilityStatus(StrEnum):
    REQUESTED = "requested"
    GRANTED = "granted"
    REVOKED = "revoked"


class MemoryKind(StrEnum):
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorldStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class PortalStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class GovernmentType(StrEnum):
    ELECTED_MONARCHY = "elected_monarchy"
    HEREDITARY_MONARCHY = "hereditary_monarchy"
    REPUBLIC = "republic"
    COUNCIL = "council"
    OTHER = "other"


class CompanyStatus(StrEnum):
    CONCEPT = "concept"
    ACTIVE = "active"
    DISSOLVED = "dissolved"


class ProductStatus(StrEnum):
    CONCEPT = "concept"
    IN_DEVELOPMENT = "in_development"
    IN_QA = "in_qa"
    RELEASED = "released"
    RETIRED = "retired"


class MachineStatus(StrEnum):
    PLANNED = "planned"
    OPERATIONAL = "operational"
    DISABLED = "disabled"


class ExperimentStatus(StrEnum):
    PROPOSED = "proposed"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class BudgetScope(StrEnum):
    GLOBAL = "global"
    AGENT = "agent"
    COMPANY = "company"
    WORLD = "world"
