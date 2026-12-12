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
    SOCIAL = "social"
    GOAL = "goal"
    FAILURE = "failure"


class MemoryTrust(StrEnum):
    """How much a memory can be relied on. Agent claims are never auto-trusted."""

    SYSTEM_OBSERVED = "system_observed"  # recorded by the platform from real events
    OWNER_PROVIDED = "owner_provided"
    AGENT_CLAIM = "agent_claim"  # model-generated, unverified
    VERIFIED = "verified"  # explicitly verified by the owner


class TaskStatus(StrEnum):
    PROPOSED = "proposed"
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


class PerformanceMode(StrEnum):
    ECO = "eco"
    NORMAL = "normal"
    ULTRA_SPEED = "ultra_speed"
    DEEP_THINKING = "deep_thinking"
    EVOLUTION = "evolution"
    CUSTOM = "custom"


class ProviderKind(StrEnum):
    OPENAI_COMPATIBLE = "openai_compatible"
    OLLAMA = "ollama"
    MOCK_TEST = "mock_test"  # ONLY for labelled automated tests


class ProviderStatus(StrEnum):
    UNKNOWN = "unknown"
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    ERROR = "error"


class GoalStatus(StrEnum):
    PROPOSED = "proposed"
    ACTIVE = "active"
    BLOCKED = "blocked"
    SUSPENDED = "suspended"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


class GoalCategory(StrEnum):
    LEARNING = "learning"
    RESEARCH = "research"
    TECHNOLOGY_ACQUISITION = "technology_acquisition"
    SOFTWARE_DEVELOPMENT = "software_development"
    BUSINESS_DEVELOPMENT = "business_development"
    CIVILIZATION_DEVELOPMENT = "civilization_development"
    SCIENTIFIC_EXPLORATION = "scientific_exploration"
    COLLABORATION = "collaboration"
    PERSONAL_SPECIALIZATION = "personal_specialization"
    PLATFORM_IMPROVEMENT = "platform_improvement"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobSource(StrEnum):
    OWNER = "owner"
    AUTONOMOUS = "autonomous"


class CycleStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BUDGET_EXCEEDED = "budget_exceeded"


class ScheduleStatus(StrEnum):
    """Scheduler-facing view of an agent (separate from lifecycle state)."""

    INACTIVE = "inactive"  # autonomy disabled
    ACTIVE = "active"  # a cycle is queued or running
    IDLE = "idle"  # autonomy enabled, nothing due
    SLEEPING = "sleeping"  # autonomy enabled, next run in the future
    WAITING_RESOURCES = "waiting_resources"  # budget exhausted / no provider
    WAITING_AUTHORIZATION = "waiting_authorization"
    PAUSED = "paused"
    FAILED = "failed"


class MessageStatus(StrEnum):
    QUEUED = "queued"
    DELIVERED = "delivered"
    READ = "read"
    REJECTED = "rejected"


class RequestStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    FULFILLED = "fulfilled"
    REJECTED = "rejected"


class ProposalStatus(StrEnum):
    PROPOSED = "proposed"
    UNDER_REVIEW = "under_review"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
