from datetime import datetime, timedelta, timezone

from app.domain.enums import ArticleStatus, ChangeType, GroupType, Impact, Risk, Role, Urgency
from app.domain.models import ApprovalFlow, AssignmentRule, CatalogItem, Change, CI, DiscoverySource, Group, Incident, IntegrationEndpoint, KnowledgeArticle, MaintenanceWindow, Problem, ReportDefinition, Service, ServiceOffering, ServiceRequest, Shift, Skill, SLADefinition, Survey, User, WorkflowRule
from app.domain.query import query_spec
from app.services.security import hash_password
from app.services.workflow import calculate_priority, create_sla_instances, next_number


async def find_one(repo, field: str, value):
    result = await repo.list(query_spec(filters={field: value}, page_size=1))
    return result.items[0] if result.items else None


async def ensure(repo, field: str, value, obj):
    existing = await find_one(repo, field, value)
    if existing:
        return existing
    return await repo.create(obj.model_dump(mode="json"))


async def seed_demo_data(repos):
    password = hash_password("Password123!")
    users = {}
    for key, name, email, roles in [
        ("admin", "Admin User", "admin@example.com", [Role.ADMIN]),
        ("manager", "Manager User", "manager@example.com", [Role.MANAGER]),
        ("agent", "Agent User", "agent@example.com", [Role.AGENT]),
        ("enduser", "End User", "user@example.com", [Role.END_USER]),
    ]:
        users[key] = await ensure(repos.users, "email", email, User(name=name, email=email, roles=roles, hashed_password=password, active=True))

    network = await ensure(repos.groups, "name", "Network Operations", Group(name="Network Operations", type=GroupType.ASSIGNMENT, member_ids=[users["agent"]["id"]]))
    desktop = await ensure(repos.groups, "name", "Desktop Support", Group(name="Desktop Support", type=GroupType.ASSIGNMENT, member_ids=[users["agent"]["id"]]))
    approvers = await ensure(repos.groups, "name", "Change Approvers", Group(name="Change Approvers", type=GroupType.APPROVAL, member_ids=[users["manager"]["id"]]))
    await ensure(repos.assignment_rules, "name", "Route network incidents", AssignmentRule(name="Route network incidents", record_type="incident", conditions={"category": "Network"}, assignment_group_id=network["id"], priority=10))
    await ensure(repos.skills, "name", "Network troubleshooting", Skill(name="Network troubleshooting", category="Network", user_ids=[users["agent"]["id"]], group_ids=[network["id"]]))
    now = datetime.now(timezone.utc)
    await ensure(repos.shifts, "name", "Network on-call", Shift(name="Network on-call", group_id=network["id"], member_ids=[users["agent"]["id"]], starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=7)))
    await ensure(repos.surveys, "name", "Service satisfaction", Survey(name="Service satisfaction", description="Tell us how the service desk handled your request."))
    await ensure(
        repos.approval_flows,
        "name",
        "Access two-stage approval",
        ApprovalFlow(
            name="Access two-stage approval",
            record_type="requested_item",
            stages=[
                {"name": "Manager review", "approver_id": users["manager"]["id"], "due_minutes": 480},
                {"name": "Service owner review", "approver_id": users["admin"]["id"], "due_minutes": 480},
            ],
        ),
    )
    await ensure(
        repos.workflow_rules,
        "name",
        "Log P1 incident follow-up",
        WorkflowRule(
            name="Log P1 incident follow-up",
            record_type="incident",
            trigger="on_create",
            conditions={"priority": "1"},
            actions=[{"type": "add_activity", "body": "P1 workflow rule matched for {{number}}", "visibility": "internal"}],
        ),
    )
    await ensure(
        repos.report_definitions,
        "name",
        "Open incidents by priority",
        ReportDefinition(owner_id=users["manager"]["id"], name="Open incidents by priority", record_type="incident", filters={"open": True}, group_by="priority", metrics=["count"], chart_type="bar", shared=True),
    )
    await ensure(repos.discovery_sources, "name", "Demo discovery simulation", DiscoverySource(name="Demo discovery simulation", type="simulation", config={"count": 2, "prefix": "demo-node", "resource_type": "server", "promote_to_ci": True}))
    await ensure(repos.integration_endpoints, "name", "Example outbound webhook", IntegrationEndpoint(name="Example outbound webhook", channel="webhook", url="https://example.invalid/supportsphere/events", event_types=["incident.*"], active=False))

    for priority, response, resolution in [("1", 15, 240), ("2", 30, 480), ("3", 120, 1440), ("4", 240, 2880)]:
        await ensure(
            repos.sla_definitions,
            "name",
            f"Incident P{priority} SLA",
            SLADefinition(name=f"Incident P{priority} SLA", applies_to_type="incident", priority=priority, response_minutes=response, resolution_minutes=resolution),
        )
    for applies_to, response, resolution in [("request", 240, 2880), ("change", 480, 4320)]:
        await ensure(
            repos.sla_definitions,
            "name",
            f"{applies_to.title()} standard SLA",
            SLADefinition(name=f"{applies_to.title()} standard SLA", applies_to_type=applies_to, priority="3", response_minutes=response, resolution_minutes=resolution),
        )

    laptop = await ensure(
        repos.catalog_items,
        "name",
        "New Laptop",
        CatalogItem(
            name="New Laptop", short_description="Request a standard corporate laptop", category="Hardware",
            description="Provision a standard laptop with approved accessories.",
            variable_schema=[
                {"name": "device_type", "label": "Device type", "type": "select", "required": True, "options": ["Windows laptop", "MacBook"]},
                {"name": "business_justification", "label": "Business justification", "type": "textarea", "required": True},
            ],
            fulfillment_group_id=desktop["id"],
        ),
    )
    access = await ensure(
        repos.catalog_items,
        "name",
        "Application Access",
        CatalogItem(
            name="Application Access", short_description="Request access to a business application", category="Access",
            variable_schema=[
                {"name": "application", "label": "Application", "type": "text", "required": True},
                {"name": "access_level", "label": "Access level", "type": "select", "required": True, "options": ["Read", "Write", "Admin"]},
            ],
            fulfillment_group_id=desktop["id"],
        ),
    )

    server = await ensure(repos.cis, "name", "core-db-01", CI(name="core-db-01", ci_class="server", attributes={"environment": "production", "os": "Linux", "ip": "10.0.1.20"}, owner_id=users["agent"]["id"]))
    app_ci = await ensure(repos.cis, "name", "erp-application", CI(name="erp-application", ci_class="application", attributes={"vendor": "Internal", "criticality": "high"}, owner_id=users["manager"]["id"], relationships=[{"type": "runs_on", "target_ci_id": server["id"]}]))
    await ensure(repos.cis, "name", "agent-laptop-01", CI(name="agent-laptop-01", ci_class="laptop", attributes={"model": "ThinkPad", "serial": "DEMO123"}, owner_id=users["agent"]["id"], relationships=[{"type": "uses", "target_ci_id": app_ci["id"]}]))

    email_service = await ensure(repos.services, "name", "Corporate Email", Service(name="Corporate Email", description="Employee email and collaboration service", type="business", owner_id=users["manager"]["id"]))
    await ensure(repos.service_offerings, "name", "Email Standard", ServiceOffering(service_id=email_service["id"], name="Email Standard", description="Standard mailbox and mobile access", tier="standard"))
    now = datetime.now(timezone.utc)
    await ensure(repos.maintenance_windows, "name", "Database patch window", MaintenanceWindow(name="Database patch window", type="maintenance", ci_id=server["id"], starts_at=now + timedelta(days=2), ends_at=now + timedelta(days=2, hours=2)))

    await ensure(repos.kb_articles, "title", "Reset your VPN password", KnowledgeArticle(title="Reset your VPN password", body="# Reset VPN password\n\n1. Open the identity portal.\n2. Choose **Forgot password**.\n3. Complete MFA and test VPN again.", category="Access", tags=["vpn", "password", "mfa"], status=ArticleStatus.PUBLISHED, author_id=users["agent"]["id"], helpful_count=8))
    await ensure(repos.kb_articles, "title", "Troubleshoot wireless connectivity", KnowledgeArticle(title="Troubleshoot wireless connectivity", body="# Wireless troubleshooting\n\n- Restart the wireless adapter.\n- Forget and rejoin the corporate SSID.\n- Check whether other devices are affected.", category="Network", tags=["wifi", "network"], status=ArticleStatus.PUBLISHED, author_id=users["agent"]["id"], helpful_count=5))
    await ensure(repos.kb_articles, "title", "New laptop request guide", KnowledgeArticle(title="New laptop request guide", body="# Laptop requests\n\nStandard laptop requests require manager approval and asset availability.", category="Hardware", tags=["laptop", "catalog"], status=ArticleStatus.PUBLISHED, author_id=users["manager"]["id"]))

    async def incident(subject, description, impact, urgency, state, category, ci_id=None, assignee=None):
        existing = await find_one(repos.incidents, "subject", subject)
        if existing:
            return existing
        priority = calculate_priority(impact, urgency)
        obj = Incident(subject=subject, description=description, impact=impact, urgency=urgency, priority=priority, state=state, category=category, ci_id=ci_id, number=await next_number(repos.incidents, "INC"), requester_id=users["enduser"]["id"], assignee_id=assignee, assignment_group_id=network["id"] if category == "Network" else desktop["id"])
        data = obj.model_dump(mode="json")
        data["sla_instances"] = await create_sla_instances(repos, "incident", data["priority"], data)
        return await repos.incidents.create(data)

    inc1 = await incident("VPN is down for the finance team", "Multiple finance users cannot connect to VPN this morning.", Impact.HIGH, Urgency.HIGH, "in_progress", "Network", app_ci["id"], users["agent"]["id"])
    inc2 = await incident("Laptop will not power on", "End user laptop does not start even with charger connected.", Impact.MEDIUM, Urgency.MEDIUM, "new", "Hardware", None, None)
    inc3 = await incident("Outlook crashes when opening large attachments", "Outlook closes unexpectedly for one user.", Impact.LOW, Urgency.MEDIUM, "resolved", "Software", None, users["agent"]["id"])

    if not await find_one(repos.requests, "subject", "New Laptop"):
        req = ServiceRequest(subject="New Laptop", description="Request a standard corporate laptop", catalog_item_id=laptop["id"], variables={"device_type": "Windows laptop", "business_justification": "New hire starting Monday"}, state="submitted", number=await next_number(repos.requests, "REQ"), requester_id=users["enduser"]["id"], assignment_group_id=desktop["id"], priority="3")
        data = req.model_dump(mode="json")
        data["sla_instances"] = await create_sla_instances(repos, "request", "3", data)
        await repos.requests.create(data)

    if not await find_one(repos.problems, "subject", "Recurring VPN instability"):
        problem = Problem(subject="Recurring VPN instability", description="Investigate repeated VPN connectivity incidents affecting multiple teams.", incident_ids=[inc1["id"]], state="investigating", number=await next_number(repos.problems, "PRB"), requester_id=users["agent"]["id"], assignee_id=users["agent"]["id"], assignment_group_id=network["id"], priority="2", workaround="Use backup VPN endpoint")
        await repos.problems.create(problem.model_dump(mode="json"))

    if not await find_one(repos.changes, "subject", "Apply database security patch"):
        now = datetime.now(timezone.utc)
        change = Change(subject="Apply database security patch", description="Apply vendor security patch to core-db-01 during maintenance window.", type=ChangeType.NORMAL, risk=Risk.MEDIUM, state="submitted", planned_start=now + timedelta(days=2), planned_end=now + timedelta(days=2, hours=2), ci_ids=[server["id"]], number=await next_number(repos.changes, "CHG"), requester_id=users["manager"]["id"], assignee_id=users["agent"]["id"], assignment_group_id=network["id"], priority="2", implementation_notes="Snapshot before patching", backout_notes="Restore snapshot if service validation fails")
        await repos.changes.create(change.model_dump(mode="json"))
