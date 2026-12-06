from enum import StrEnum


class Role(StrEnum):
    END_USER = "end_user"
    AGENT = "agent"
    MANAGER = "manager"
    ADMIN = "admin"


class Priority(StrEnum):
    P1 = "1"
    P2 = "2"
    P3 = "3"
    P4 = "4"


class Impact(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Urgency(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class IncidentState(StrEnum):
    NEW = "new"
    TRIAGE = "triage"
    IN_PROGRESS = "in_progress"
    ON_HOLD = "on_hold"
    RESOLVED = "resolved"
    CLOSED = "closed"


class RequestStage(StrEnum):
    SUBMITTED = "submitted"
    APPROVAL = "approval"
    FULFILLMENT = "fulfillment"
    COMPLETED = "completed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class ProblemState(StrEnum):
    NEW = "new"
    INVESTIGATING = "investigating"
    KNOWN_ERROR = "known_error"
    RESOLVED = "resolved"
    CLOSED = "closed"


class ChangeState(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"
    IMPLEMENTED = "implemented"
    CLOSED = "closed"


class ChangeType(StrEnum):
    STANDARD = "standard"
    NORMAL = "normal"
    EMERGENCY = "emergency"


class Risk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class CIStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    RETIRED = "retired"


class ArticleStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    RETIRED = "retired"


class SLAState(StrEnum):
    ON_TRACK = "on_track"
    BREACHING = "breaching"
    BREACHED = "breached"
    MET = "met"
    PAUSED = "paused"


class GroupType(StrEnum):
    ASSIGNMENT = "assignment"
    APPROVAL = "approval"


class ActivityType(StrEnum):
    WORK_NOTE = "work_note"
    CUSTOMER_COMMENT = "customer_comment"
    SYSTEM_EVENT = "system_event"
    EMAIL = "email"


class TaskState(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ApprovalState(StrEnum):
    REQUESTED = "requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class EventStatus(StrEnum):
    PENDING = "pending"
    PROCESSED = "processed"
    FAILED = "failed"


class OutageState(StrEnum):
    ACTIVE = "active"
    RESOLVED = "resolved"


class ServiceType(StrEnum):
    BUSINESS = "business"
    TECHNICAL = "technical"
    APPLICATION = "application"


class ContractState(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
