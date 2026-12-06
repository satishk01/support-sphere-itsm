from collections import Counter
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import agent_roles, get_current_user, get_repos
from app.domain.query import query_spec
from app.services.workflow import parse_dt

router = APIRouter(tags=["metrics-audit"])


@router.get("/metrics/overview")
async def metrics_overview(repos=Depends(get_repos), user=Depends(agent_roles)):
    incidents = (await repos.incidents.list(query_spec(filters={"active": True}, page_size=200))).items
    requests = (await repos.requests.list(query_spec(filters={"active": True}, page_size=200))).items
    requested_items = (await repos.requested_items.list(query_spec(filters={"active": True}, page_size=200))).items
    changes = (await repos.changes.list(query_spec(filters={"active": True}, page_size=200))).items
    tasks = (await repos.tasks.list(query_spec(filters={"active": True}, page_size=200))).items
    approvals = (await repos.approvals.list(query_spec(filters={"state": "requested", "active": True}, page_size=200))).items
    outages = (await repos.outages.list(query_spec(filters={"state": "active", "active": True}, page_size=200))).items
    open_incidents = [x for x in incidents if x.get("state") not in {"resolved", "closed"}]
    open_requests = [x for x in requests if x.get("state") not in {"completed", "rejected", "cancelled"}]
    open_items = [x for x in requested_items if x.get("state") not in {"completed", "rejected", "cancelled"}]
    open_tasks = [x for x in tasks if x.get("state") not in {"completed", "cancelled"}]
    open_changes = [x for x in changes if x.get("state") not in {"closed", "rejected"}]
    by_priority = Counter(x.get("priority") or "unset" for x in open_incidents)
    queues = Counter((x.get("assignment_group_id") or "unassigned") for x in open_incidents)
    by_category = Counter((x.get("category") or "Uncategorized") for x in open_incidents)
    request_states = Counter(x.get("state") or "unknown" for x in open_requests)
    now = datetime.now(timezone.utc)
    breaching = []
    breached = 0
    for record_type, records in [("incident", open_incidents), ("request", open_requests), ("change", open_changes)]:
        for ticket in records:
            for sla in ticket.get("sla_instances", []):
                state = sla.get("state")
                due = parse_dt(sla.get("due_at"))
                if state == "breached" or (due and due < now):
                    breached += 1
                    breaching.append({"id": ticket["id"], "number": ticket.get("number"), "subject": ticket.get("subject"), "state": ticket.get("state"), "due_at": sla.get("due_at"), "type": record_type})
                    break
                if state == "breaching":
                    breaching.append({"id": ticket["id"], "number": ticket.get("number"), "subject": ticket.get("subject"), "state": ticket.get("state"), "due_at": sla.get("due_at"), "type": record_type})
                    break
    aging = sorted(open_incidents, key=lambda x: x.get("created_at", ""))[:10]
    my_tasks = [x for x in open_tasks if x.get("assignee_id") == user["id"]]
    return {
        "open_incidents": len(open_incidents),
        "open_by_priority": dict(by_priority),
        "incident_by_category": dict(by_category),
        "sla_breaches": breached,
        "queue_counts": dict(queues),
        "open_requests": len(open_requests),
        "open_requested_items": len(open_items),
        "request_by_state": dict(request_states),
        "open_changes": len(open_changes),
        "open_tasks": len(open_tasks),
        "my_open_tasks": len(my_tasks),
        "pending_approvals": len(approvals),
        "active_outages": len(outages),
        "breaching_soon": breaching[:10],
        "aging_incidents": [{"id": x["id"], "number": x.get("number"), "subject": x.get("subject"), "created_at": x.get("created_at")} for x in aging],
    }


@router.get("/audit")
async def list_audit(record_type: str | None = None, record_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.audit_entries.list(query_spec(filters={"record_type": record_type, "record_id": record_id}, page=page, page_size=page_size, sort="-created_at"))


@router.get("/notifications")
async def list_notifications(repos=Depends(get_repos), user=Depends(get_current_user)):
    return await repos.notifications.list(query_spec(filters={"user_id": user["id"]}, page_size=50, sort="-created_at"))


@router.post("/notifications/read-all")
async def mark_all_notifications_read(repos=Depends(get_repos), user=Depends(get_current_user)):
    unread = await repos.notifications.list(query_spec(filters={"user_id": user["id"], "read": False}, page_size=200))
    for notification in unread.items:
        await repos.notifications.update(notification["id"], {"read": True})
    return {"ok": True, "updated": len(unread.items)}


@router.post("/notifications/{notification_id}/read")
async def mark_notification_read(notification_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    notification = await repos.notifications.get(notification_id)
    if not notification or notification.get("user_id") != user["id"]:
        raise HTTPException(404, "Notification not found")
    return await repos.notifications.update(notification_id, {"read": True})
