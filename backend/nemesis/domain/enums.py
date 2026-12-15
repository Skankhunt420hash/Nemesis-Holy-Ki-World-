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
    OMNIROUTE = "omniroute"  # OpenAI-compatible OmniRoute gateway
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


# --------------------------------------------------------------- Phase 03


class CapabilityAvailability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    REQUESTED = "requested"
    RESEARCHING = "researching"
    DEVELOPING = "developing"
    TESTING = "testing"
    AWAITING_AUTHORIZATION = "awaiting_authorization"
    INSTALLED = "installed"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    FAILED = "failed"
    DEPRECATED = "deprecated"


class ExecutionStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    DENIED = "denied"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    AWAITING_AUTHORIZATION = "awaiting_authorization"


class AutonomyProfile(StrEnum):
    OBSERVER = "observer"
    RESEARCHER = "researcher"
    DEVELOPER = "developer"
    ENTREPRENEUR = "entrepreneur"
    SCIENTIST = "scientist"
    CUSTOM = "custom"


class ArtifactKind(StrEnum):
    RESEARCH_REPORT = "research_report"
    SOURCE_CODE = "source_code"
    PROJECT_ARCHIVE = "project_archive"
    TEST_REPORT = "test_report"
    CONNECTOR_PACKAGE = "connector_package"
    TOOL_PACKAGE = "tool_package"
    INTEGRATION_PROPOSAL = "integration_proposal"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    DOCUMENTATION = "documentation"
    BUILD_OUTPUT = "build_output"
    DATA = "data"
    OTHER = "other"


class ResearchStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ForgeKind(StrEnum):
    TOOL = "tool"
    CONNECTOR = "connector"


class ForgeStatus(StrEnum):
    DRAFT = "draft"
    DEVELOPING = "developing"
    TESTING = "testing"
    VALIDATED = "validated"
    FAILED = "failed"
    UNVERIFIED = "unverified"  # code exists, external service unavailable for functional tests
    REGISTERED = "registered"
    DISABLED = "disabled"


class AcquisitionStatus(StrEnum):
    MISSING = "missing"
    RESEARCHING = "researching"
    TECHNOLOGY_SELECTED = "technology_selected"
    PROPOSAL_READY = "proposal_ready"
    DEVELOPING = "developing"
    TESTING = "testing"
    VALIDATED = "validated"
    AWAITING_AUTHORIZATION = "awaiting_authorization"
    REGISTERED = "registered"
    ACTIVE = "active"
    EVALUATED = "evaluated"
    FAILED = "failed"
    REJECTED = "rejected"


class SkillKind(StrEnum):
    INSTRUCTION = "instruction"
    CAPABILITY = "capability"
    WORKFLOW = "workflow"
    CONNECTOR = "connector"


class IntegrationKind(StrEnum):
    OPENHANDS = "openhands"
    OPENCLAW = "openclaw"
    COMFYUI = "comfyui"
    SEARXNG = "searxng"


class VerificationStatus(StrEnum):
    LIVE_VERIFIED = "live_verified"
    IMPLEMENTED_NOT_LIVE_VERIFIED = "implemented_not_live_verified"
    BLOCKED = "blocked"
    NOT_IMPLEMENTED = "not_implemented"


class AuthorizationStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class CostClass(StrEnum):
    LOCAL = "local"
    FREE_TIER = "free_tier"
    PAID = "paid"
    UNKNOWN = "unknown"  # never treated as free


class ModelTaskKind(StrEnum):
    GENERAL = "general"
    RESEARCH = "research"
    CODING = "coding"
    PLANNING = "planning"
    STRUCTURED = "structured"
    EVALUATION = "evaluation"
    CREATIVE = "creative"
    EVOLUTION = "evolution"
