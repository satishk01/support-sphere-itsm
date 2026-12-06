from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any

from app.domain.enums import Impact, IncidentState, Priority, SLAState, Urgency
from app.domain.models import SLAInstance
from app.domain.query import query_spec


def calculate_priority(impact: str, urgency: str) -> Priority:
    matrix = {
        (Impact.HIGH, Urgency.HIGH): Priority.P1,
        (Impact.HIGH, Urgency.MEDIUM): Priority.P2,
        (Impact.HIGH, Urgency.LOW): Priority.P3,
        (Impact.MEDIUM, Urgency.HIGH): Priority.P2,
        (Impact.MEDIUM, Urgency.MEDIUM): Priority.P3,
        (Impact.MEDIUM, Urgency.LOW): Priority.P4,
        (Impact.LOW, Urgency.HIGH): Priority.P3,
        (Impact.LOW, Urgency.MEDIUM): Priority.P4,
        (Impact.LOW, Urgency.LOW): Priority.P4,
    }
    return matrix.get((Impact(impact), Urgency(urgency)), Priority.P3)


async def next_number(repo, prefix: str) -> str:
    page = await repo.list(query_spec(page=1, page_size=1))
    return f"{prefix}{page.total + 1001}"


WORKFLOW_RUNNING: ContextVar[bool] = ContextVar("workflow_running", default=False)
WORKFLOW_RECORD_TYPES = {"incident", "request", "requested_item", "problem", "change", "task", "approval", "alert", "outage", "improvement", "release"}


async def audit(repos, record_type: str, record_id: str, actor_id: str | None, action: str, before: dict | None = None, after: dict | None = None, note: str | None = None):
    changes: dict[str, Any] = {}
    if before is not None and after is not None:
        for key, new_value in after.items():
            if key in {"updated_at"}:
                continue
            old_value = before.get(key)
            if old_value != new_value:
                changes[key] = {"before": old_value, "after": new_value}
    entry = {
        "record_type": record_type,
        "record_id": record_id,
        "actor_id": actor_id,
        "action": action,
        "changes": changes,
        "note": note,
    }
    from app.domain.models import AuditEntry
    model = AuditEntry(**entry)
    created = await repos.audit_entries.create(model.model_dump(mode="json"))
    await emit_event(repos, f"{record_type}.{action}", record_type, record_id, actor_id, {"changes": changes})
    if record_type in WORKFLOW_RECORD_TYPES and after is not None and not WORKFLOW_RUNNING.get():
        token = WORKFLOW_RUNNING.set(True)
        try:
            await run_workflow_rules(repos, record_type, record_id, action, before, after, actor_id)
        finally:
            WORKFLOW_RUNNING.reset(token)
    return created


async def emit_event(repos, event_type: str, record_type: str, record_id: str, actor_id: str | None = None, payload: dict | None = None):
    from app.domain.enums import EventStatus
    from app.domain.models import DomainEvent
    from app.services.integrations import dispatch_integrations
    model = DomainEvent(event_type=event_type, record_type=record_type, record_id=record_id, actor_id=actor_id, payload=payload or {})
    created = await repos.events.create(model.model_dump(mode="json"))
    try:
        from app.config import get_settings
        await dispatch_integrations(repos, created, get_settings())
        return await repos.events.update(created["id"], {"status": EventStatus.PROCESSED.value, "processed_at": datetime.now(timezone.utc).isoformat()})
    except Exception:
        await repos.events.update(created["id"], {"status": EventStatus.FAILED.value, "processed_at": datetime.now(timezone.utc).isoformat()})
        return created


async def add_activity(repos, record_type: str, record_id: str, actor_id: str | None, body: str, type: str = "work_note", visibility: str = "internal", channel: str = "web"):
    from app.domain.models import ActivityEntry
    model = ActivityEntry(record_type=record_type, record_id=record_id, type=type, author_id=actor_id, body=body, visibility=visibility, channel=channel)
    created = await repos.activity_entries.create(model.model_dump(mode="json"))
    await emit_event(repos, f"{record_type}.comment", record_type, record_id, actor_id, {"activity_type": type})
    return created


async def notify(repos, user_id: str | None, message: str, record_type: str | None = None, record_id: str | None = None):
    if not user_id:
        return None
    from app.domain.models import Notification
    model = Notification(user_id=user_id, message=message, record_type=record_type, record_id=record_id)
    return await repos.notifications.create(model.model_dump(mode="json"))


async def apply_assignment_rules(repos, record_type: str, record: dict) -> dict:
    rules = await repos.assignment_rules.list(query_spec(filters={"record_type": record_type, "active": True}, page_size=100, sort="priority"))
    for rule in rules.items:
        if not conditions_match(record, rule.get("conditions")):
            continue
        if rule.get("assignment_group_id") and not record.get("assignment_group_id"):
            record["assignment_group_id"] = rule["assignment_group_id"]
        if rule.get("assignee_id") and not record.get("assignee_id"):
            record["assignee_id"] = rule["assignee_id"]
        if record.get("assignment_group_id") and not record.get("assignee_id"):
            now = datetime.now(timezone.utc).isoformat()
            shifts = await repos.shifts.list(query_spec(filters={"group_id": record["assignment_group_id"], "active": True}, page_size=50))
            for shift in shifts.items:
                if shift.get("starts_at", "") <= now <= shift.get("ends_at", "") and shift.get("member_ids"):
                    record["assignee_id"] = shift["member_ids"][0]
                    break
        return record
    return record


async def notify_ticket_change(repos, record_type: str, before: dict, after: dict, actor_id: str | None):
    if record_type not in {"incident", "request", "problem", "change"}:
        return
    number = after.get("number") or "Ticket"
    subject = after.get("subject") or "record"
    record_id = after.get("id")
    assignee_id = after.get("assignee_id")
    if assignee_id and assignee_id != before.get("assignee_id") and assignee_id != actor_id:
        await notify(repos, assignee_id, f"You were assigned {number}: {subject}", record_type, record_id)
    if after.get("state") != before.get("state"):
        requester_id = after.get("requester_id")
        if requester_id and requester_id != actor_id:
            await notify(repos, requester_id, f"{number} changed from {before.get('state')} to {after.get('state')}", record_type, record_id)


def conditions_match(record: dict | None, conditions: dict | None, before: dict | None = None) -> bool:
    if not conditions:
        return True
    record = record or {}
    for key, expected in conditions.items():
        actual = record.get(key)
        if isinstance(expected, dict) and "op" in expected:
            op = expected.get("op")
            value = expected.get("value")
            if op == "eq" and actual != value:
                return False
            if op == "ne" and actual == value:
                return False
            if op == "in" and actual not in (value or []):
                return False
            if op == "not_in" and actual in (value or []):
                return False
            if op == "contains" and str(value).lower() not in str(actual or "").lower():
                return False
            if op == "exists" and actual is None:
                return False
            if op == "not_exists" and actual is not None:
                return False
            if op == "changed" and (before or {}).get(key) == actual:
                return False
            continue
        if isinstance(expected, list):
            if actual not in expected:
                return False
        elif actual != expected:
            return False
    return True


def add_business_minutes(start: datetime, minutes: int, schedule: dict | None = None) -> datetime:
    schedule = schedule or {}
    workdays = set(schedule.get("workdays", [0, 1, 2, 3, 4]))
    holidays = set(schedule.get("holidays", []))
    start_parts = str(schedule.get("start_time", "09:00")).split(":")
    end_parts = str(schedule.get("end_time", "17:00")).split(":")
    start_clock = (int(start_parts[0]), int(start_parts[1]))
    end_clock = (int(end_parts[0]), int(end_parts[1]))
    current = start
    remaining = minutes
    while remaining > 0:
        day_start = current.replace(hour=start_clock[0], minute=start_clock[1], second=0, microsecond=0)
        day_end = current.replace(hour=end_clock[0], minute=end_clock[1], second=0, microsecond=0)
        working_day = current.weekday() in workdays and current.date().isoformat() not in holidays
        if not working_day or current >= day_end:
            current = (current + timedelta(days=1)).replace(hour=start_clock[0], minute=start_clock[1], second=0, microsecond=0)
            continue
        if current < day_start:
            current = day_start
        available = int((day_end - current).total_seconds() // 60)
        if available >= remaining:
            return current + timedelta(minutes=remaining)
        remaining -= available
        current = day_end
    return current


async def create_sla_instances(repos, applies_to_type: str, priority: str | None, record: dict | None = None) -> list[dict]:
    if not priority:
        return []
    spec = query_spec(filters={"applies_to_type": applies_to_type, "priority": priority, "active": True}, page_size=20)
    defs = await repos.sla_definitions.list(spec)
    now = datetime.now(timezone.utc)
    instances: list[dict] = []
    for definition in defs.items:
        if not conditions_match(record, definition.get("conditions")):
            continue
        schedule = await repos.schedules.get(definition["schedule_id"]) if definition.get("schedule_id") else None
        use_business = bool(definition.get("business_hours"))
        response_due = add_business_minutes(now, definition["response_minutes"], schedule) if use_business else now + timedelta(minutes=definition["response_minutes"])
        resolution_due = add_business_minutes(now, definition["resolution_minutes"], schedule) if use_business else now + timedelta(minutes=definition["resolution_minutes"])
        instances.append(SLAInstance(definition_id=definition["id"], target_type="response", due_at=response_due).model_dump(mode="json"))
        instances.append(SLAInstance(definition_id=definition["id"], target_type="resolution", due_at=resolution_due).model_dump(mode="json"))
    return instances


def parse_dt(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def refresh_sla_instances(ticket: dict) -> list[dict]:
    now = datetime.now(timezone.utc)
    state = ticket.get("state")
    paused = state in {"on_hold"}
    completed = state in {"resolved", "closed", "completed", "implemented"}
    refreshed = []
    for inst in ticket.get("sla_instances", []):
        item = dict(inst)
        due = parse_dt(item.get("due_at"))
        breached_at = parse_dt(item.get("breached_at"))
        met_at = parse_dt(item.get("met_at"))
        paused_at = parse_dt(item.get("paused_at"))
        already_breached = item.get("state") == SLAState.BREACHED or breached_at is not None
        current_pause_seconds = 0

        if paused:
            if not paused_at:
                paused_at = now
                item["paused_at"] = now.isoformat()
            current_pause_seconds = max(0, int((now - paused_at).total_seconds()))
            item["state"] = SLAState.PAUSED
        else:
            if paused_at:
                pause_seconds = max(0, int((now - paused_at).total_seconds()))
                item["paused_seconds"] = int(item.get("paused_seconds", 0)) + pause_seconds
                if due:
                    due = due + timedelta(seconds=pause_seconds)
                    item["due_at"] = due.isoformat()
                item["paused_at"] = None

            if completed:
                if already_breached or (due and now > due):
                    item["state"] = SLAState.BREACHED
                    item["breached_at"] = (breached_at or due or now).isoformat()
                else:
                    item["state"] = SLAState.MET
                    item["met_at"] = (met_at or now).isoformat()
            elif already_breached or (due and now > due):
                item["state"] = SLAState.BREACHED
                item["breached_at"] = (breached_at or due or now).isoformat()
            elif due and (due - now).total_seconds() < 3600:
                item["state"] = SLAState.BREACHING
            else:
                item["state"] = SLAState.ON_TRACK

        created = parse_dt(ticket.get("created_at")) or now
        item["elapsed_seconds"] = max(0, int((now - created).total_seconds()) - int(item.get("paused_seconds", 0)) - current_pause_seconds)
        refreshed.append(item)
    return refreshed


def workflow_record_repo(repos, record_type: str):
    mapping = {
        "incident": repos.incidents,
        "request": repos.requests,
        "requested_item": repos.requested_items,
        "problem": repos.problems,
        "change": repos.changes,
        "task": repos.tasks,
        "approval": repos.approvals,
        "alert": repos.alerts,
        "outage": repos.outages,
        "improvement": repos.improvements,
        "release": repos.releases,
    }
    return mapping.get(record_type)


def workflow_trigger(action: str, before: dict | None, after: dict | None) -> str:
    if before is None:
        return "on_create"
    if action.startswith("approval_"):
        return "on_approval"
    if before.get("state") != (after or {}).get("state"):
        return "on_state_change"
    return "on_update"


def render_workflow_text(template: str, record: dict) -> str:
    rendered = template or ""
    for key, value in record.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            rendered = rendered.replace("{{" + key + "}}", str(value if value is not None else ""))
    return rendered


async def notify_approvers(repos, approval: dict):
    approver_ids = [approval.get("approver_id")] if approval.get("approver_id") else []
    if approval.get("approver_group_id"):
        group = await repos.groups.get(approval["approver_group_id"])
        approver_ids.extend((group or {}).get("member_ids", []))
    for approver_id in dict.fromkeys(filter(None, approver_ids)):
        await notify(repos, approver_id, f"Approval requested for {approval['record_type']} {approval['record_id']}", approval["record_type"], approval["record_id"])


async def create_flow_stage_approval(repos, flow: dict, record_type: str, record_id: str, stage_index: int, actor_id: str | None = None):
    from app.domain.models import Approval
    stages = flow.get("stages") or []
    if stage_index >= len(stages):
        return None
    stage = stages[stage_index]
    due_at = None
    if stage.get("due_minutes"):
        due_at = datetime.now(timezone.utc) + timedelta(minutes=int(stage["due_minutes"]))
    approval = Approval(
        record_type=record_type,
        record_id=record_id,
        stage=stage.get("name") or f"Stage {stage_index + 1}",
        flow_id=flow["id"],
        stage_index=stage_index,
        approver_id=stage.get("approver_id"),
        approver_group_id=stage.get("approver_group_id"),
        due_at=due_at,
    )
    created = await repos.approvals.create(approval.model_dump(mode="json"))
    await notify_approvers(repos, created)
    return created


async def start_approval_flow(repos, record_type: str, record: dict, flow_id: str | None = None, actor_id: str | None = None):
    flow = await repos.approval_flows.get(flow_id) if flow_id else None
    if not flow:
        flows = await repos.approval_flows.list(query_spec(filters={"record_type": record_type, "active": True}, page_size=50, sort="created_at"))
        flow = next((item for item in flows.items if conditions_match(record, item.get("conditions"))), None)
    if not flow or not flow.get("active", True):
        return None
    return await create_flow_stage_approval(repos, flow, record_type, record["id"], 0, actor_id)


async def advance_approval_flow(repos, approval: dict, actor_id: str | None = None):
    if not approval.get("flow_id"):
        return None
    flow = await repos.approval_flows.get(approval["flow_id"])
    if not flow:
        return None
    next_index = int(approval.get("stage_index", 0)) + 1
    if next_index >= len(flow.get("stages") or []):
        return None
    return await create_flow_stage_approval(repos, flow, approval["record_type"], approval["record_id"], next_index, actor_id)


async def execute_workflow_action(repos, rule: dict, action: dict, record: dict, actor_id: str | None) -> str:
    action_type = action.get("type")
    record_type = rule.get("record_type")
    record_id = record["id"]
    if action_type == "set_fields":
        fields = dict(action.get("fields") or {})
        if action.get("field"):
            fields[action["field"]] = action.get("value")
        fields = {key: render_workflow_text(str(value), record) if isinstance(value, str) else value for key, value in fields.items()}
        if fields:
            repo = workflow_record_repo(repos, record_type)
            before = dict(record)
            updated = await repo.update(record_id, fields)
            record.update(updated or fields)
            await audit(repos, record_type, record_id, actor_id, "workflow_update", before, record)
        return "set_fields"
    if action_type == "create_task":
        from app.domain.models import WorkTask
        task = WorkTask(
            parent_type=action.get("parent_type") or record_type,
            parent_id=record_id,
            subject=render_workflow_text(action.get("subject") or f"Workflow task for {record.get('number', record_id)}", record),
            description=render_workflow_text(action.get("description") or "", record),
            priority=action.get("priority") or record.get("priority"),
            assignee_id=action.get("assignee_id"),
            assignment_group_id=action.get("assignment_group_id"),
            due_at=datetime.now(timezone.utc) + timedelta(minutes=int(action["due_minutes"])) if action.get("due_minutes") else None,
        )
        await repos.tasks.create(task.model_dump(mode="json"))
        return "create_task"
    if action_type == "request_approval":
        from app.domain.models import Approval
        approval = Approval(
            record_type=record_type,
            record_id=record_id,
            stage=action.get("stage") or rule.get("name", "approval"),
            approver_id=action.get("approver_id"),
            approver_group_id=action.get("approver_group_id"),
            due_at=datetime.now(timezone.utc) + timedelta(minutes=int(action["due_minutes"])) if action.get("due_minutes") else None,
        )
        created = await repos.approvals.create(approval.model_dump(mode="json"))
        await notify_approvers(repos, created)
        return "request_approval"
    if action_type == "request_approval_flow":
        created = await start_approval_flow(repos, record_type, record, action.get("flow_id"), actor_id)
        if not created:
            raise ValueError("No matching active approval flow")
        return "request_approval_flow"
    if action_type == "notify":
        message = render_workflow_text(action.get("message") or f"Workflow notification for {record.get('number', record_id)}", record)
        user_ids = [action.get("user_id")] if action.get("user_id") else []
        if action.get("group_id"):
            group = await repos.groups.get(action["group_id"])
            user_ids.extend((group or {}).get("member_ids", []))
        for user_id in dict.fromkeys(filter(None, user_ids)):
            await notify(repos, user_id, message, record_type, record_id)
        return "notify"
    if action_type == "add_activity":
        await add_activity(
            repos,
            record_type,
            record_id,
            actor_id,
            render_workflow_text(action.get("body") or "Workflow update", record),
            action.get("activity_type", "system_event"),
            action.get("visibility", "internal"),
            "workflow",
        )
        return "add_activity"
    if action_type == "emit_event":
        await emit_event(repos, action.get("event_type") or f"{record_type}.workflow", record_type, record_id, actor_id, action.get("payload") or {})
        return "emit_event"
    if action_type == "start_flow":
        from app.services.flows import create_run
        flow = await repos.workflow_flows.get(action.get("flow_id", ""))
        if not flow or not flow.get("active", True):
            raise ValueError("Workflow flow was not found")
        await create_run(repos, flow, record_type, record, actor_id)
        return "start_flow"
    return "skipped"


async def run_workflow_rules(repos, record_type: str, record_id: str, action: str, before: dict | None, after: dict, actor_id: str | None):
    from app.domain.models import WorkflowExecution
    trigger = workflow_trigger(action, before, after)
    rules = await repos.workflow_rules.list(query_spec(filters={"record_type": record_type, "active": True}, page_size=200, sort="order,created_at"))
    repo = workflow_record_repo(repos, record_type)
    record = (await repo.get(record_id) if repo and after.get("id") != record_id else dict(after)) or dict(after)
    for rule in rules.items:
        rule_trigger = rule.get("trigger", "on_update")
        if rule_trigger not in {"any", trigger}:
            continue
        if not conditions_match(record, rule.get("conditions"), before):
            continue
        actions_run: list[str] = []
        status = "success"
        error = None
        try:
            for workflow_action in rule.get("actions") or []:
                actions_run.append(await execute_workflow_action(repos, rule, workflow_action, record, actor_id))
        except Exception as exc:
            status = "failed"
            error = str(exc)[:1000]
        execution = WorkflowExecution(rule_id=rule["id"], record_type=record_type, record_id=record["id"], trigger=trigger, actor_id=actor_id, status=status, actions_run=actions_run, error=error)
        await repos.workflow_executions.create(execution.model_dump(mode="json"))

    from app.services.flows import start_matching_flows
    await start_matching_flows(repos, record_type, trigger, record, actor_id)


CHANGE_TRANSITIONS = {
    "draft": {"submitted"},
    "submitted": {"approved", "rejected"},
    "approved": {"implemented", "closed"},
    "rejected": {"closed"},
    "implemented": {"closed"},
    "closed": set(),
}


def assert_change_transition(current: str, target: str):
    if target not in CHANGE_TRANSITIONS.get(current, set()):
        raise ValueError(f"Illegal change transition from {current} to {target}")


INCIDENT_REOPENABLE = {"resolved", "closed"}
