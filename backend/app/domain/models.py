from datetime import datetime, timezone
from typing import Any
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field

from .enums import (
    ActivityType, ApprovalState, ArticleStatus, ChangeState, ChangeType, CIStatus,
    ContractState, EventStatus, GroupType, Impact, IncidentState, OutageState,
    Priority, ProblemState, RequestStage, Risk, Role, ServiceType, SLAState,
    TaskState, Urgency,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid4())


class DomainModel(BaseModel):
    model_config = ConfigDict(use_enum_values=True, populate_by_name=True)


class BaseRecord(DomainModel):
    id: str = Field(default_factory=new_id)
    tenant_id: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Tenant(DomainModel):
    id: str = Field(default_factory=new_id)
    name: str
    slug: str
    plan: str = "standard"
    status: str = "active"  # trial | active | suspended | cancelled
    billing_email: str | None = None
    seats: int = 25
    settings: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    active: bool = True


class User(BaseRecord):
    name: str
    email: str
    roles: list[Role] = Field(default_factory=lambda: [Role.END_USER])
    group_ids: list[str] = Field(default_factory=list)
    title: str | None = None
    department: str | None = None
    manager_id: str | None = None
    location: str | None = None
    phone: str | None = None
    active: bool = True
    platform_admin: bool = False
    hashed_password: str


class UserOut(BaseRecord):
    name: str
    email: str
    roles: list[Role]
    group_ids: list[str] = Field(default_factory=list)
    title: str | None = None
    department: str | None = None
    manager_id: str | None = None
    location: str | None = None
    phone: str | None = None
    active: bool = True
    platform_admin: bool = False


class Group(BaseRecord):
    name: str
    type: GroupType = GroupType.ASSIGNMENT
    member_ids: list[str] = Field(default_factory=list)
    active: bool = True


class CatalogVariable(DomainModel):
    name: str
    label: str
    type: str = "text"  # text | textarea | select | boolean | date
    required: bool = False
    options: list[str] = Field(default_factory=list)


class CatalogItem(BaseRecord):
    name: str
    short_description: str
    description: str = ""
    category: str = "General"
    variable_schema: list[CatalogVariable] = Field(default_factory=list)
    variable_set_ids: list[str] = Field(default_factory=list)
    fulfillment_group_id: str | None = None
    requires_approval: bool = False
    approver_id: str | None = None
    approver_group_id: str | None = None
    delivery_minutes: int | None = None
    item_type: str = "catalog_item"  # catalog_item | record_producer
    target_record_type: str | None = None
    version: int = 1
    price: float | None = None
    recurring: bool = False
    availability_conditions: dict[str, Any] = Field(default_factory=dict)
    dependency_item_ids: list[str] = Field(default_factory=list)
    recommendation_tags: list[str] = Field(default_factory=list)
    active: bool = True


class CatalogVariableSet(BaseRecord):
    name: str
    description: str = ""
    variables: list[CatalogVariable] = Field(default_factory=list)
    active: bool = True


class CatalogPolicy(BaseRecord):
    name: str
    catalog_item_id: str | None = None
    conditions: dict[str, Any] = Field(default_factory=dict)
    actions: list[dict[str, Any]] = Field(default_factory=list)  # hide | show | require | optional | set_value
    order: int = 100
    active: bool = True


class CatalogBundle(BaseRecord):
    name: str
    description: str = ""
    item_ids: list[str] = Field(default_factory=list)
    conditions: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class WorkNote(DomainModel):
    author_id: str
    note: str
    created_at: datetime = Field(default_factory=utcnow)


class SLAInstance(DomainModel):
    definition_id: str | None = None
    target_type: str = "resolution"  # response | resolution
    due_at: datetime
    elapsed_seconds: int = 0
    paused_seconds: int = 0
    paused_at: datetime | None = None
    state: SLAState = SLAState.ON_TRACK
    breached_at: datetime | None = None
    met_at: datetime | None = None


class TicketBase(BaseRecord):
    number: str = ""
    subject: str
    description: str = ""
    state: str = "new"
    priority: Priority | None = None
    requester_id: str = ""
    assignee_id: str | None = None
    assignment_group_id: str | None = None
    sla_instances: list[SLAInstance] = Field(default_factory=list)
    work_notes: list[WorkNote] = Field(default_factory=list)
    active: bool = True


class Incident(TicketBase):
    state: IncidentState = IncidentState.NEW
    impact: Impact = Impact.MEDIUM
    urgency: Urgency = Urgency.MEDIUM
    category: str | None = None
    subcategory: str | None = None
    ci_id: str | None = None
    service_id: str | None = None
    service_offering_id: str | None = None
    contact_channel: str = "portal"
    location: str | None = None
    parent_incident_id: str | None = None
    related_incident_ids: list[str] = Field(default_factory=list)
    watch_user_ids: list[str] = Field(default_factory=list)
    outage_id: str | None = None
    major: bool = False
    major_state: str | None = None
    commander_id: str | None = None
    communication_plan: dict[str, Any] = Field(default_factory=dict)
    post_incident_review: str | None = None
    reopen_count: int = 0
    resolution_notes: str | None = None
    close_code: str | None = None


class ServiceRequest(TicketBase):
    state: RequestStage = RequestStage.SUBMITTED
    catalog_item_id: str
    item_ids: list[str] = Field(default_factory=list)
    bundle_id: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    approvals: list[dict[str, Any]] = Field(default_factory=list)


class Problem(TicketBase):
    state: ProblemState = ProblemState.NEW
    incident_ids: list[str] = Field(default_factory=list)
    root_cause: str | None = None
    workaround: str | None = None
    known_error: bool = False
    rca: dict[str, Any] = Field(default_factory=dict)
    known_error_article_id: str | None = None
    workaround_published: bool = False


class Change(TicketBase):
    state: ChangeState = ChangeState.DRAFT
    type: ChangeType = ChangeType.NORMAL
    risk: Risk = Risk.MEDIUM
    risk_score: int | None = None
    risk_assessment: dict[str, Any] = Field(default_factory=dict)
    standard_change_template_id: str | None = None
    cab_meeting_id: str | None = None
    pir_notes: str | None = None
    pir_completed_at: datetime | None = None
    planned_start: datetime | None = None
    planned_end: datetime | None = None
    implementation_notes: str | None = None
    backout_notes: str | None = None
    ci_ids: list[str] = Field(default_factory=list)


class CIRelationship(DomainModel):
    type: str
    target_ci_id: str


class CI(BaseRecord):
    name: str
    ci_class: str
    attributes: dict[str, Any] = Field(default_factory=dict)
    status: CIStatus = CIStatus.ACTIVE
    owner_id: str | None = None
    relationships: list[CIRelationship] = Field(default_factory=list)
    active: bool = True


class KnowledgeArticle(BaseRecord):
    title: str
    body: str
    category: str = "General"
    tags: list[str] = Field(default_factory=list)
    status: ArticleStatus = ArticleStatus.DRAFT
    author_id: str | None = None
    views: int = 0
    helpful_count: int = 0
    version: int = 1
    versions: list[dict[str, Any]] = Field(default_factory=list)
    ownership_group_id: str | None = None
    subscriber_ids: list[str] = Field(default_factory=list)
    template_id: str | None = None
    active: bool = True


class KnowledgeTemplate(BaseRecord):
    name: str
    body_template: str = ""
    category: str = "General"
    active: bool = True


class SLADefinition(BaseRecord):
    name: str
    applies_to_type: str = "incident"
    agreement_type: str = "sla"  # sla | ola | underpinning_contract
    priority: Priority
    response_minutes: int
    resolution_minutes: int
    conditions: dict[str, Any] = Field(default_factory=dict)
    schedule_id: str | None = None
    business_hours: bool = False
    warning_pct: int = 75
    escalation_group_id: str | None = None
    active: bool = True


class AuditEntry(BaseRecord):
    record_type: str
    record_id: str
    actor_id: str | None = None
    action: str
    changes: dict[str, Any] = Field(default_factory=dict)
    note: str | None = None


class Notification(BaseRecord):
    user_id: str
    message: str
    read: bool = False
    record_type: str | None = None
    record_id: str | None = None


class ActivityEntry(BaseRecord):
    record_type: str
    record_id: str
    type: ActivityType = ActivityType.WORK_NOTE
    author_id: str | None = None
    body: str
    visibility: str = "internal"  # internal | public | system
    channel: str = "web"
    parent_id: str | None = None


class Attachment(BaseRecord):
    record_type: str
    record_id: str
    filename: str
    content_type: str = "application/octet-stream"
    size: int = 0
    storage_path: str
    storage_backend: str = "local"
    uploaded_by: str | None = None


class WorkTask(BaseRecord):
    parent_type: str
    parent_id: str
    subject: str
    description: str = ""
    state: TaskState = TaskState.OPEN
    priority: Priority | None = None
    assignee_id: str | None = None
    assignment_group_id: str | None = None
    due_at: datetime | None = None
    order: int = 0
    depends_on_ids: list[str] = Field(default_factory=list)
    completed_at: datetime | None = None
    active: bool = True


class Approval(BaseRecord):
    record_type: str
    record_id: str
    stage: str = "approval"
    flow_id: str | None = None
    stage_index: int = 0
    approver_id: str | None = None
    approver_group_id: str | None = None
    state: ApprovalState = ApprovalState.REQUESTED
    comments: str | None = None
    due_at: datetime | None = None
    decided_at: datetime | None = None
    delegated_to_id: str | None = None
    workflow_run_id: str | None = None
    active: bool = True


class DomainEvent(BaseRecord):
    event_type: str
    record_type: str
    record_id: str
    actor_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    status: EventStatus = EventStatus.PENDING
    processed_at: datetime | None = None


class BusinessSchedule(BaseRecord):
    name: str
    timezone: str = "UTC"
    workdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    start_time: str = "09:00"
    end_time: str = "17:00"
    holidays: list[str] = Field(default_factory=list)
    active: bool = True


class SavedView(BaseRecord):
    owner_id: str
    name: str
    route: str
    params: dict[str, Any] = Field(default_factory=dict)
    columns: list[str] = Field(default_factory=list)
    shared: bool = False
    active: bool = True


class Service(BaseRecord):
    name: str
    description: str = ""
    type: ServiceType = ServiceType.BUSINESS
    owner_id: str | None = None
    operational_status: str = "operational"
    active: bool = True


class ServiceOffering(BaseRecord):
    service_id: str
    name: str
    description: str = ""
    tier: str = "standard"
    price: float | None = None
    commitment: str | None = None
    active: bool = True


class Outage(BaseRecord):
    service_id: str | None = None
    ci_id: str | None = None
    incident_id: str | None = None
    title: str
    description: str = ""
    state: OutageState = OutageState.ACTIVE
    started_at: datetime = Field(default_factory=utcnow)
    resolved_at: datetime | None = None
    active: bool = True


class RequestedItem(TicketBase):
    request_id: str
    catalog_item_id: str
    variables: dict[str, Any] = Field(default_factory=dict)
    approvals: list[dict[str, Any]] = Field(default_factory=list)
    state: RequestStage = RequestStage.SUBMITTED


class Vendor(BaseRecord):
    name: str
    description: str = ""
    website: str | None = None
    primary_contact: str | None = None
    active: bool = True


class Contract(BaseRecord):
    vendor_id: str | None = None
    name: str
    contract_number: str | None = None
    state: ContractState = ContractState.DRAFT
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    value: float | None = None
    active: bool = True


class Asset(BaseRecord):
    name: str
    asset_tag: str | None = None
    asset_type: str = "hardware"
    ci_id: str | None = None
    owner_id: str | None = None
    vendor_id: str | None = None
    contract_id: str | None = None
    stockroom_id: str | None = None
    purchase_order_id: str | None = None
    status: str = "in_stock"
    cost: float | None = None
    purchased_at: datetime | None = None
    disposed_at: datetime | None = None
    active: bool = True


class ChangeTemplate(BaseRecord):
    name: str
    description: str = ""
    fields: dict[str, Any] = Field(default_factory=dict)
    risk: Risk = Risk.LOW
    auto_approve: bool = True
    requires_cab: bool = False
    active: bool = True


class CABMeeting(BaseRecord):
    name: str
    scheduled_at: datetime
    agenda: str = ""
    change_ids: list[str] = Field(default_factory=list)
    attendee_ids: list[str] = Field(default_factory=list)
    status: str = "scheduled"  # scheduled | in_progress | completed | cancelled
    notes: str = ""
    active: bool = True


class PurchaseOrder(BaseRecord):
    number: str | None = None
    vendor_id: str | None = None
    status: str = "draft"  # draft | ordered | received | cancelled
    lines: list[dict[str, Any]] = Field(default_factory=list)
    total_cost: float = 0
    ordered_at: datetime | None = None
    received_at: datetime | None = None
    active: bool = True


class StockRoom(BaseRecord):
    name: str
    location: str = ""
    active: bool = True


class TransferOrder(BaseRecord):
    number: str | None = None
    asset_id: str
    from_stockroom_id: str | None = None
    to_stockroom_id: str | None = None
    status: str = "draft"  # draft | in_transit | received | cancelled
    shipped_at: datetime | None = None
    received_at: datetime | None = None
    active: bool = True


class SoftwareEntitlement(BaseRecord):
    name: str
    product: str = ""
    vendor_id: str | None = None
    contract_id: str | None = None
    license_metric: str = "per_device"
    licenses_purchased: int = 0
    licenses_allocated: int = 0
    expires_at: datetime | None = None
    active: bool = True


class AssignmentRule(BaseRecord):
    name: str
    record_type: str = "incident"
    conditions: dict[str, Any] = Field(default_factory=dict)
    assignment_group_id: str | None = None
    assignee_id: str | None = None
    priority: int = 100
    active: bool = True


class Skill(BaseRecord):
    name: str
    category: str = "General"
    parent_id: str | None = None
    user_ids: list[str] = Field(default_factory=list)
    group_ids: list[str] = Field(default_factory=list)
    active: bool = True


class Shift(BaseRecord):
    name: str
    group_id: str
    member_ids: list[str] = Field(default_factory=list)
    timezone: str = "UTC"
    starts_at: datetime
    ends_at: datetime
    rotation: str = "weekly"
    active: bool = True


class MaintenanceWindow(BaseRecord):
    name: str
    type: str = "maintenance"  # maintenance | blackout
    service_id: str | None = None
    ci_id: str | None = None
    starts_at: datetime
    ends_at: datetime
    active: bool = True


class Survey(BaseRecord):
    name: str
    description: str = ""
    scale_min: int = 1
    scale_max: int = 5
    active: bool = True


class SurveyResponse(BaseRecord):
    survey_id: str
    record_type: str | None = None
    record_id: str | None = None
    requester_id: str | None = None
    rating: int
    comments: str = ""


class ImprovementInitiative(BaseRecord):
    title: str
    description: str = ""
    source_record_type: str | None = None
    source_record_id: str | None = None
    owner_id: str | None = None
    state: str = "proposed"
    priority: Priority | None = None
    due_at: datetime | None = None
    active: bool = True


class Release(BaseRecord):
    name: str
    version: str
    description: str = ""
    state: str = "planned"
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    change_ids: list[str] = Field(default_factory=list)
    active: bool = True


class WorkflowRule(BaseRecord):
    name: str
    description: str = ""
    record_type: str = "incident"
    trigger: str = "on_update"  # on_create | on_update | on_state_change | on_approval | any
    conditions: dict[str, Any] = Field(default_factory=dict)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    order: int = 100
    active: bool = True


class WorkflowExecution(BaseRecord):
    rule_id: str
    record_type: str
    record_id: str
    trigger: str
    actor_id: str | None = None
    status: str = "success"  # success | failed | skipped
    actions_run: list[str] = Field(default_factory=list)
    error: str | None = None


class WorkflowFlow(BaseRecord):
    name: str
    description: str = ""
    record_type: str = "incident"
    trigger: str = "on_update"  # on_create | on_update | on_state_change | on_approval | any
    conditions: dict[str, Any] = Field(default_factory=dict)
    entry_node_id: str
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)
    version: int = 1
    active: bool = True


class WorkflowFlowRun(BaseRecord):
    flow_id: str
    record_type: str
    record_id: str
    actor_id: str | None = None
    current_node_id: str | None = None
    status: str = "running"  # running | waiting | completed | failed | cancelled
    wait_type: str | None = None  # timer | approval
    waiting_until: datetime | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    completed_nodes: list[str] = Field(default_factory=list)
    error: str | None = None


class ApprovalFlow(BaseRecord):
    name: str
    description: str = ""
    record_type: str = "requested_item"
    conditions: dict[str, Any] = Field(default_factory=dict)
    stages: list[dict[str, Any]] = Field(default_factory=list)
    active: bool = True


class ReportDefinition(BaseRecord):
    owner_id: str
    name: str
    description: str = ""
    record_type: str = "incident"
    filters: dict[str, Any] = Field(default_factory=dict)
    group_by: str | None = None
    date_field: str | None = None
    date_bucket: str = "day"  # day | week | month
    metrics: list[str] = Field(default_factory=lambda: ["count"])
    columns: list[str] = Field(default_factory=list)
    chart_type: str = "table"  # table | bar | line | pie
    shared: bool = False
    schedule: str | None = None
    last_run_at: datetime | None = None
    active: bool = True


class IntegrationEndpoint(BaseRecord):
    name: str
    channel: str = "webhook"  # webhook | slack | teams | smtp
    url: str | None = None
    event_types: list[str] = Field(default_factory=list)
    template: str = "{{event_type}} on {{record_type}} {{record_id}}"
    to_addresses: list[str] = Field(default_factory=list)
    active: bool = True


class IntegrationDelivery(BaseRecord):
    endpoint_id: str
    event_id: str | None = None
    event_type: str
    record_type: str | None = None
    record_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    status: str = "pending"  # pending | delivered | failed | skipped
    attempts: int = 0
    response_status: int | None = None
    response_body: str | None = None
    error: str | None = None
    delivered_at: datetime | None = None
    next_attempt_at: datetime | None = None
    max_attempts: int = 3
    dead_lettered_at: datetime | None = None
    active: bool = True


class InboundEmail(BaseRecord):
    mailbox: str = "support"
    sender: str
    subject: str
    body: str = ""
    record_type: str | None = None
    record_id: str | None = None
    parsed_fields: dict[str, Any] = Field(default_factory=dict)
    status: str = "received"  # received | processed | failed
    error: str | None = None
    active: bool = True


class IntegrationSecret(BaseRecord):
    name: str
    secret_type: str = "generic"  # generic | basic_auth | bearer_token | oauth_client | cloud
    value_ciphertext: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    last_rotated_at: datetime | None = None
    active: bool = True


class ConnectorDefinition(BaseRecord):
    name: str
    description: str = ""
    base_url: str | None = None
    auth_secret_id: str | None = None
    actions: list[dict[str, Any]] = Field(default_factory=list)
    active: bool = True


class ImportDefinition(BaseRecord):
    name: str
    source_type: str = "api"  # api | inline
    endpoint: str | None = None
    target_record_type: str = "incident"
    transform_map: dict[str, Any] = Field(default_factory=dict)
    match_field: str | None = None
    defaults: dict[str, Any] = Field(default_factory=dict)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    active: bool = True


class ImportRun(BaseRecord):
    definition_id: str
    status: str = "running"  # running | completed | failed
    total: int = 0
    created_count: int = 0
    updated_count: int = 0
    errors: list[str] = Field(default_factory=list)
    created_record_ids: list[str] = Field(default_factory=list)
    finished_at: datetime | None = None


class MailboxConfig(BaseRecord):
    name: str
    mailbox: str = "support"
    host: str
    port: int = 993
    username: str
    password_secret_id: str | None = None
    use_tls: bool = True
    folder: str = "INBOX"
    default_fields: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class DiscoverySource(BaseRecord):
    name: str
    type: str = "api"  # api | agentless | import | cloud | simulation
    endpoint: str | None = None
    schedule: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    credentials_ref: str | None = None
    last_run_at: datetime | None = None
    last_status: str | None = None
    active: bool = True


class DiscoveredResource(BaseRecord):
    source_id: str
    external_id: str
    name: str
    resource_type: str = "unknown"
    status: str = "discovered"
    attributes: dict[str, Any] = Field(default_factory=dict)
    ci_id: str | None = None
    last_seen_at: datetime | None = None
    active: bool = True


class DiscoveryRun(BaseRecord):
    source_id: str
    mode: str
    status: str = "running"  # running | completed | failed
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    discovered_count: int = 0
    created_ci_ids: list[str] = Field(default_factory=list)
    updated_ci_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class ReconciliationRule(BaseRecord):
    name: str
    resource_type: str | None = None
    ci_class: str | None = None
    match_fields: list[str] = Field(default_factory=list)
    priority: int = 100
    active: bool = True


class ServiceMap(BaseRecord):
    name: str
    root_ci_id: str
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=utcnow)
    active: bool = True


class AlertRule(BaseRecord):
    name: str
    conditions: dict[str, Any] = Field(default_factory=dict)
    action: str = "group"  # group | suppress | create_incident
    group_key_template: str | None = None
    auto_create_incident: bool = False
    priority: int = 100
    active: bool = True


class MonitoringConnector(BaseRecord):
    name: str
    connector_type: str = "generic"  # generic | prometheus | datadog | cloudwatch | custom
    endpoint: str | None = None
    auth_secret_id: str | None = None
    field_map: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class Alert(BaseRecord):
    source: str
    severity: str = "info"
    title: str
    message: str = ""
    ci_id: str | None = None
    service_id: str | None = None
    dedupe_key: str | None = None
    group_key: str | None = None
    parent_alert_id: str | None = None
    correlation_rule_id: str | None = None
    occurrence_count: int = 1
    last_seen_at: datetime | None = None
    incident_id: str | None = None
    state: str = "open"
    suppressed: bool = False
    suppression_reason: str | None = None
    active: bool = True


class ProcessSnapshot(BaseRecord):
    process_name: str
    record_type: str = "incident"
    metrics: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class ScheduledJob(BaseRecord):
    name: str
    job_type: str = "custom_event"  # custom_event | report_run | report_subscription | integration_retry | discovery_run | workflow_resume | import_run | mailbox_poll
    interval_seconds: int = 300
    config: dict[str, Any] = Field(default_factory=dict)
    next_run_at: datetime = Field(default_factory=utcnow)
    last_run_at: datetime | None = None
    last_status: str | None = None
    run_count: int = 0
    active: bool = True


class JobExecution(BaseRecord):
    job_id: str
    status: str = "running"  # running | success | failed
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class ReportExecution(BaseRecord):
    report_id: str | None = None
    job_id: str | None = None
    actor_id: str | None = None
    status: str = "success"
    generated_at: datetime = Field(default_factory=utcnow)
    total: int = 0
    groups: list[dict[str, Any]] = Field(default_factory=list)
    series: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class Dashboard(BaseRecord):
    owner_id: str
    name: str
    description: str = ""
    layout: list[dict[str, Any]] = Field(default_factory=list)
    shared: bool = False
    active: bool = True


class DashboardWidget(BaseRecord):
    dashboard_id: str
    title: str
    type: str = "report"  # report | metric | text
    report_id: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    position: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class ReportSubscription(BaseRecord):
    report_id: str
    owner_id: str
    recipient_user_ids: list[str] = Field(default_factory=list)
    recipient_emails: list[str] = Field(default_factory=list)
    integration_endpoint_id: str | None = None
    interval_seconds: int = 86400
    next_run_at: datetime = Field(default_factory=utcnow)
    last_run_at: datetime | None = None
    last_status: str | None = None
    active: bool = True
