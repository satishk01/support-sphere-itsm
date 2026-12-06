import base64
import re
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import admin_roles, agent_roles, get_current_user, get_repos
from app.config import get_settings
from app.domain.enums import ActivityType, ApprovalState, TaskState
from app.domain.models import ActivityEntry, Approval, Attachment, BusinessSchedule, DomainEvent, SavedView, WorkTask
from app.domain.query import query_spec
from app.services.storage import create_storage
from app.services.tenancy import current_tenant
from app.services.workflow import add_activity, audit, emit_event

router = APIRouter(tags=["platform"])

RECORD_TYPES = {"incident", "request", "requested_item", "problem", "change", "ci", "service", "outage", "kb_article", "task", "approval"}


def repo_for(repos, record_type: str):
    mapping = {
        "incident": repos.incidents,
        "request": repos.requests,
        "requested_item": repos.requested_items,
        "problem": repos.problems,
        "change": repos.changes,
        "ci": repos.cis,
        "service": repos.services,
        "outage": repos.outages,
        "kb_article": repos.kb_articles,
        "task": repos.tasks,
        "approval": repos.approvals,
    }
    return mapping.get(record_type)


async def can_access_record(repos, record_type: str, record_id: str, user: dict, write: bool = False) -> dict:
    repo = repo_for(repos, record_type)
    if not repo:
        raise HTTPException(400, "Unsupported record_type")
    record = await get_or_404(repo, record_id, record_type.replace("_", " ").title())
    roles = set(user.get("roles", []))
    if roles.intersection({"agent", "manager", "admin"}):
        return record
    if write:
        raise HTTPException(403, "Insufficient permissions")
    if record.get("requester_id") == user["id"] or record.get("owner_id") == user["id"]:
        return record
    if record_type == "task" and record.get("assignee_id") == user["id"]:
        return record
    if record_type == "approval" and record.get("approver_id") == user["id"]:
        return record
    raise HTTPException(403, "You can only access your own records")


class ActivityIn(BaseModel):
    record_type: str
    record_id: str
    body: str = Field(min_length=1)
    type: ActivityType = ActivityType.CUSTOMER_COMMENT
    channel: str = "web"


@router.get("/activities")
async def list_activities(record_type: str, record_id: str, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    await can_access_record(repos, record_type, record_id, user)
    filters = {"record_type": record_type, "record_id": record_id}
    roles = set(user.get("roles", []))
    result = await repos.activity_entries.list(query_spec(filters=filters, page=page, page_size=page_size, sort="created_at"))
    if not roles.intersection({"agent", "manager", "admin"}):
        result.items = [x for x in result.items if x.get("visibility") in {"public", "system"}]
        result.total = len(result.items)
    return result


@router.post("/activities", status_code=201)
async def create_activity(payload: ActivityIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    await can_access_record(repos, payload.record_type, payload.record_id, user)
    roles = set(user.get("roles", []))
    activity_type = payload.type if roles.intersection({"agent", "manager", "admin"}) else "customer_comment"
    visibility = "internal" if activity_type == "work_note" else "public"
    return await add_activity(repos, payload.record_type, payload.record_id, user["id"], payload.body, activity_type, visibility, payload.channel)


class AttachmentIn(BaseModel):
    record_type: str
    record_id: str
    filename: str
    content_type: str = "application/octet-stream"
    content_base64: str


def safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return cleaned or "attachment"


@router.get("/attachments")
async def list_attachments(record_type: str | None = None, record_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    if record_type and record_id:
        await can_access_record(repos, record_type, record_id, user)
    elif not set(user.get("roles", [])).intersection({"agent", "manager", "admin"}):
        raise HTTPException(403, "Insufficient permissions")
    return await repos.attachments.list(query_spec(filters={"record_type": record_type, "record_id": record_id}, page=page, page_size=page_size, sort="-created_at"))


@router.post("/attachments", status_code=201)
async def create_attachment(payload: AttachmentIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    await can_access_record(repos, payload.record_type, payload.record_id, user, write=False)
    try:
        content = base64.b64decode(payload.content_base64, validate=True)
    except Exception:
        raise HTTPException(400, "content_base64 is not valid base64")
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, "Attachments are limited to 10 MB")
    settings = get_settings()
    storage = create_storage(settings)
    filename = safe_filename(payload.filename)
    key = f"{current_tenant()}/{payload.record_type}/{payload.record_id}/{uuid4().hex}-{filename}"
    stored_key = await storage.put(key, content, payload.content_type)
    item = Attachment(record_type=payload.record_type, record_id=payload.record_id, filename=filename, content_type=payload.content_type, size=len(content), storage_path=stored_key, storage_backend=storage.backend, uploaded_by=user["id"])
    created = await repos.attachments.create(item.model_dump(mode="json"))
    await audit(repos, payload.record_type, payload.record_id, user["id"], "attachment", None, {"filename": filename})
    return created


@router.get("/attachments/{attachment_id}/download")
async def download_attachment(attachment_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = await get_or_404(repos.attachments, attachment_id, "Attachment")
    await can_access_record(repos, item["record_type"], item["record_id"], user)
    settings = get_settings()
    storage = create_storage(settings)
    try:
        content = await storage.get(item["storage_path"])
    except FileNotFoundError:
        raise HTTPException(404, "Attachment content not found")
    return Response(content, media_type=item.get("content_type") or "application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{item.get("filename") or "attachment"}"'})


@router.delete("/attachments/{attachment_id}")
async def delete_attachment(attachment_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = await get_or_404(repos.attachments, attachment_id, "Attachment")
    roles = set(user.get("roles", []))
    if item.get("uploaded_by") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the uploader or a manager can remove this attachment")
    await create_storage(get_settings()).delete(item["storage_path"])
    await repos.attachments.delete(attachment_id)
    await audit(repos, item["record_type"], item["record_id"], user["id"], "attachment_removed", item, None)
    return {"ok": True}


class TaskIn(BaseModel):
    parent_type: str
    parent_id: str
    subject: str = Field(min_length=1)
    description: str = ""
    priority: str | None = None
    assignee_id: str | None = None
    assignment_group_id: str | None = None
    due_at: datetime | None = None
    order: int = 0
    depends_on_ids: list[str] = []


class TaskPatch(BaseModel):
    subject: str | None = None
    description: str | None = None
    state: TaskState | None = None
    priority: str | None = None
    assignee_id: str | None = None
    assignment_group_id: str | None = None
    due_at: datetime | None = None
    order: int | None = None
    depends_on_ids: list[str] | None = None
    active: bool | None = None


@router.get("/tasks")
async def list_tasks(parent_type: str | None = None, parent_id: str | None = None, assignee_id: str | None = None, state: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    roles = set(user.get("roles", []))
    filters = {"parent_type": parent_type, "parent_id": parent_id, "assignee_id": assignee_id, "state": state, "active": True}
    if not roles.intersection({"agent", "manager", "admin"}):
        filters["assignee_id"] = user["id"]
    if parent_type and parent_id:
        await can_access_record(repos, parent_type, parent_id, user)
    return await repos.tasks.list(query_spec(filters=filters, page=page, page_size=page_size, sort="order,created_at"))


@router.post("/tasks", status_code=201)
async def create_task(payload: TaskIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    await can_access_record(repos, payload.parent_type, payload.parent_id, user)
    item = WorkTask(**payload.model_dump())
    created = await repos.tasks.create(item.model_dump(mode="json"))
    await audit(repos, payload.parent_type, payload.parent_id, user["id"], "task_created", None, created)
    await emit_event(repos, "task.created", "task", created["id"], user["id"], {"parent_type": payload.parent_type, "parent_id": payload.parent_id})
    return created


@router.patch("/tasks/{task_id}")
async def patch_task(task_id: str, payload: TaskPatch, repos=Depends(get_repos), user=Depends(get_current_user)):
    before = await get_or_404(repos.tasks, task_id, "Task")
    roles = set(user.get("roles", []))
    if not roles.intersection({"agent", "manager", "admin"}) and before.get("assignee_id") != user["id"]:
        raise HTTPException(403, "Only assigned users or agents can update this task")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    if patch.get("state") == TaskState.COMPLETED.value:
        patch["completed_at"] = datetime.now(timezone.utc).isoformat()
    updated = await repos.tasks.update(task_id, patch)
    await audit(repos, "task", task_id, user["id"], "update", before, updated)
    return updated


class ApprovalIn(BaseModel):
    record_type: str
    record_id: str
    stage: str = "approval"
    approver_id: str | None = None
    approver_group_id: str | None = None
    due_at: datetime | None = None


class ApprovalDecision(BaseModel):
    decision: ApprovalState
    comments: str | None = None


@router.get("/approvals")
async def list_approvals(record_type: str | None = None, record_id: str | None = None, state: str | None = None, approver_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    roles = set(user.get("roles", []))
    filters = {"record_type": record_type, "record_id": record_id, "state": state, "approver_id": approver_id, "active": True}
    if not roles.intersection({"agent", "manager", "admin"}):
        filters["approver_id"] = user["id"]
    return await repos.approvals.list(query_spec(filters=filters, page=page, page_size=page_size, sort="-created_at"))


@router.post("/approvals", status_code=201)
async def request_approval(payload: ApprovalIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    await can_access_record(repos, payload.record_type, payload.record_id, user)
    if not payload.approver_id and not payload.approver_group_id:
        raise HTTPException(400, "approver_id or approver_group_id is required")
    item = Approval(**payload.model_dump())
    created = await repos.approvals.create(item.model_dump(mode="json"))
    await audit(repos, payload.record_type, payload.record_id, user["id"], "approval_requested", None, created)
    from app.services.workflow import notify
    approver_ids = [created["approver_id"]] if created.get("approver_id") else []
    if created.get("approver_group_id"):
        group = await repos.groups.get(created["approver_group_id"])
        approver_ids.extend((group or {}).get("member_ids", []))
    for approver_id in dict.fromkeys(filter(None, approver_ids)):
        await notify(repos, approver_id, f"Approval requested for {payload.record_type} {payload.record_id}", payload.record_type, payload.record_id)
    return created


@router.post("/approvals/{approval_id}/decision")
async def decide_approval(approval_id: str, payload: ApprovalDecision, repos=Depends(get_repos), user=Depends(get_current_user)):
    approval = await get_or_404(repos.approvals, approval_id, "Approval")
    roles = set(user.get("roles", []))
    allowed = approval.get("approver_id") == user["id"] or approval.get("delegated_to_id") == user["id"] or roles.intersection({"manager", "admin"})
    if not allowed and approval.get("approver_group_id"):
        group = await repos.groups.get(approval["approver_group_id"])
        allowed = user["id"] in (group or {}).get("member_ids", [])
    if not allowed:
        raise HTTPException(403, "You are not an approver for this record")
    if approval.get("state") != ApprovalState.REQUESTED.value:
        raise HTTPException(400, "Approval is already decided")
    if payload.decision not in {ApprovalState.APPROVED, ApprovalState.REJECTED}:
        raise HTTPException(400, "Decision must be approved or rejected")
    patch = {"state": payload.decision.value, "comments": payload.comments, "decided_at": datetime.now(timezone.utc).isoformat()}
    updated = await repos.approvals.update(approval_id, patch)
    await audit(repos, approval["record_type"], approval["record_id"], user["id"], f"approval_{payload.decision}", approval, updated)
    await emit_event(repos, f"approval.{payload.decision}", approval["record_type"], approval["record_id"], user["id"], {"approval_id": approval_id})
    if payload.decision == ApprovalState.APPROVED:
        from app.services.workflow import advance_approval_flow
        await advance_approval_flow(repos, updated, user["id"])
    if approval["record_type"] == "requested_item":
        approvals = await repos.approvals.list(query_spec(filters={"record_type": "requested_item", "record_id": approval["record_id"], "active": True}, page_size=200))
        if any(item.get("state") == ApprovalState.REJECTED.value for item in approvals.items):
            next_state = "rejected"
        elif not any(item.get("state") == ApprovalState.REQUESTED.value for item in approvals.items):
            next_state = "fulfillment"
        else:
            next_state = None
        if next_state:
            item = await patch_record(repos.requested_items, repos, approval["record_id"], {"state": next_state}, "requested_item", user["id"], "approval_decision")
            from app.api.catalog import sync_parent_request_state
            await sync_parent_request_state(repos, item["request_id"], user["id"])
    return updated


@router.get("/events")
async def list_events(record_type: str | None = None, record_id: str | None = None, status: str | None = None, page: int = 1, page_size: int = 100, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.events.list(query_spec(filters={"record_type": record_type, "record_id": record_id, "status": status}, page=page, page_size=page_size, sort="-created_at"))


class ScheduleIn(BaseModel):
    name: str
    timezone: str = "UTC"
    workdays: list[int] = [0, 1, 2, 3, 4]
    start_time: str = "09:00"
    end_time: str = "17:00"
    holidays: list[str] = []
    active: bool = True


class SchedulePatch(BaseModel):
    name: str | None = None
    timezone: str | None = None
    workdays: list[int] | None = None
    start_time: str | None = None
    end_time: str | None = None
    holidays: list[str] | None = None
    active: bool | None = None


@router.get("/schedules")
async def list_schedules(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.schedules.list(query_spec(filters={"active": True}, page=page, page_size=page_size))


@router.post("/schedules", status_code=201)
async def create_schedule(payload: ScheduleIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    item = BusinessSchedule(**payload.model_dump())
    return await repos.schedules.create(item.model_dump(mode="json"))


@router.patch("/schedules/{schedule_id}")
async def patch_schedule(schedule_id: str, payload: SchedulePatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    before = await get_or_404(repos.schedules, schedule_id, "Schedule")
    updated = await repos.schedules.update(schedule_id, payload.model_dump(exclude_unset=True, mode="json"))
    await audit(repos, "schedule", schedule_id, user["id"], "update", before, updated)
    return updated


class SavedViewIn(BaseModel):
    name: str
    route: str
    params: dict = {}
    columns: list[str] = []
    shared: bool = False


@router.get("/saved-views")
async def list_saved_views(route: str | None = None, repos=Depends(get_repos), user=Depends(get_current_user)):
    result = await repos.saved_views.list(query_spec(filters={"route": route, "active": True}, page_size=200))
    result.items = [x for x in result.items if x.get("owner_id") == user["id"] or x.get("shared")]
    result.total = len(result.items)
    return result


@router.post("/saved-views", status_code=201)
async def create_saved_view(payload: SavedViewIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = SavedView(**payload.model_dump(), owner_id=user["id"])
    if payload.shared and not set(user.get("roles", [])).intersection({"manager", "admin"}):
        item.shared = False
    return await repos.saved_views.create(item.model_dump(mode="json"))


@router.delete("/saved-views/{view_id}")
async def delete_saved_view(view_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    view = await get_or_404(repos.saved_views, view_id, "Saved view")
    if view.get("owner_id") != user["id"] and "admin" not in set(user.get("roles", [])):
        raise HTTPException(403, "Only the owner can delete this view")
    return {"ok": await repos.saved_views.delete(view_id)}


@router.delete("/schedules/{schedule_id}")
async def delete_schedule(schedule_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    before = await get_or_404(repos.schedules, schedule_id, "Schedule")
    updated = await repos.schedules.update(schedule_id, {"active": False})
    await audit(repos, "schedule", schedule_id, user["id"], "retire", before, updated)
    return {"ok": True}
