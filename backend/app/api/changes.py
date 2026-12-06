from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import agent_roles, get_repos, manager_roles
from app.domain.enums import ChangeState, ChangeType, Risk
from app.domain.models import Change, WorkNote
from app.domain.query import query_spec
from app.services.workflow import apply_assignment_rules, assert_change_transition, audit, create_sla_instances, next_number, parse_dt

router = APIRouter(prefix="/changes", tags=["changes"])


class ChangeCreate(BaseModel):
    subject: str
    description: str = ""
    type: ChangeType = ChangeType.NORMAL
    risk: Risk = Risk.MEDIUM
    planned_start: datetime | None = None
    planned_end: datetime | None = None
    implementation_notes: str | None = None
    backout_notes: str | None = None
    ci_ids: list[str] = []


class ChangePatch(BaseModel):
    subject: str | None = None
    description: str | None = None
    type: ChangeType | None = None
    risk: Risk | None = None
    planned_start: datetime | None = None
    planned_end: datetime | None = None
    implementation_notes: str | None = None
    backout_notes: str | None = None
    ci_ids: list[str] | None = None
    assignee_id: str | None = None
    assignment_group_id: str | None = None


class NoteRequest(BaseModel):
    note: str


async def transition(repos, change_id: str, target: ChangeState, user: dict, action: str):
    before = await get_or_404(repos.changes, change_id, "Change")
    try:
        assert_change_transition(before.get("state"), target.value)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return await patch_record(repos.changes, repos, change_id, {"state": target.value}, "change", user["id"], action)


@router.get("")
async def list_changes(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, state: str | None = None, risk: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.changes, user, {"state": state, "risk": risk, "active": True}, page, page_size, sort, q, scope_end_users=False)


@router.post("", status_code=201)
async def create_change(payload: ChangeCreate, repos=Depends(get_repos), user=Depends(agent_roles)):
    obj = Change(**payload.model_dump(), number=await next_number(repos.changes, "CHG"), requester_id=user["id"], priority="3")
    data = obj.model_dump(mode="json")
    await apply_assignment_rules(repos, "change", data)
    data["sla_instances"] = await create_sla_instances(repos, "change", data["priority"], data)
    created = await repos.changes.create(data)
    await audit(repos, "change", created["id"], user["id"], "create", None, created)
    return created


@router.get("/calendar")
async def change_calendar(start: str | None = None, end: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    changes = await repos.changes.list(query_spec(filters={"active": True}, page_size=200, sort="planned_start"))
    windows = await repos.maintenance_windows.list(query_spec(filters={"active": True}, page_size=200, sort="starts_at"))
    outages = await repos.outages.list(query_spec(filters={"state": "active", "active": True}, page_size=200))
    start_dt = parse_dt(start)
    end_dt = parse_dt(end)

    def overlaps(item_start, item_end):
        if not start_dt and not end_dt:
            return True
        s = parse_dt(item_start)
        e = parse_dt(item_end)
        if not s and not e:
            return False
        s = s or datetime.min.replace(tzinfo=timezone.utc)
        e = e or datetime.max.replace(tzinfo=timezone.utc)
        if start_dt and e < start_dt:
            return False
        if end_dt and s > end_dt:
            return False
        return True

    return {
        "changes": [x for x in changes.items if overlaps(x.get("planned_start"), x.get("planned_end"))],
        "maintenance_windows": [x for x in windows.items if overlaps(x.get("starts_at"), x.get("ends_at"))],
        "outages": outages.items,
    }


def window_overlaps(a_start, a_end, b_start, b_end):
    a_s, a_e, b_s, b_e = parse_dt(a_start), parse_dt(a_end), parse_dt(b_start), parse_dt(b_end)
    if not a_s or not a_e or not b_s or not b_e:
        return False
    return a_s < b_e and b_s < a_e


@router.get("/{change_id}/conflicts")
async def change_conflicts(change_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    change = await get_or_404(repos.changes, change_id, "Change")
    start, end = change.get("planned_start"), change.get("planned_end")
    conflicts = []
    if not start or not end:
        return {"items": [{"type": "schedule", "message": "Planned start and end are required for conflict analysis"}], "total": 1}

    changes = await repos.changes.list(query_spec(filters={"active": True}, page_size=200))
    change_cis = set(change.get("ci_ids", []))
    for other in changes.items:
        if other["id"] == change_id or other.get("state") in {"closed", "rejected"}:
            continue
        shared_cis = sorted(change_cis.intersection(other.get("ci_ids", [])))
        if shared_cis and window_overlaps(start, end, other.get("planned_start"), other.get("planned_end")):
            conflicts.append({"type": "change", "id": other["id"], "number": other.get("number"), "subject": other.get("subject"), "shared_ci_ids": shared_cis})

    windows = await repos.maintenance_windows.list(query_spec(filters={"active": True}, page_size=200))
    for window in windows.items:
        ci_match = not window.get("ci_id") or window.get("ci_id") in change_cis
        if ci_match and window_overlaps(start, end, window.get("starts_at"), window.get("ends_at")):
            conflicts.append({"type": window.get("type", "maintenance"), "id": window["id"], "name": window.get("name"), "ci_id": window.get("ci_id")})

    outages = await repos.outages.list(query_spec(filters={"state": "active", "active": True}, page_size=200))
    for outage in outages.items:
        if outage.get("ci_id") in change_cis:
            conflicts.append({"type": "outage", "id": outage["id"], "title": outage.get("title"), "ci_id": outage.get("ci_id")})
    return {"items": conflicts, "total": len(conflicts)}


@router.get("/{change_id}")
async def get_change(change_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.changes, change_id, "Change")


@router.patch("/{change_id}")
async def patch_change(change_id: str, payload: ChangePatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.changes, change_id, "Change")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    assignment_only = set(patch).issubset({"assignee_id", "assignment_group_id"})
    if before.get("state") not in {"draft", "submitted"} and not assignment_only:
        raise HTTPException(400, "Only draft or submitted changes can be edited")
    return await patch_record(repos.changes, repos, change_id, patch, "change", user["id"])


@router.delete("/{change_id}")
async def delete_change(change_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.changes, change_id, "Change")
    updated = await repos.changes.update(change_id, {"active": False})
    await audit(repos, "change", change_id, user["id"], "retire", before, updated)
    return {"ok": True}


@router.post("/{change_id}/submit")
async def submit_change(change_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await transition(repos, change_id, ChangeState.SUBMITTED, user, "submit")


@router.post("/{change_id}/approve")
async def approve_change(change_id: str, repos=Depends(get_repos), user=Depends(manager_roles)):
    return await transition(repos, change_id, ChangeState.APPROVED, user, "approve")


@router.post("/{change_id}/reject")
async def reject_change(change_id: str, repos=Depends(get_repos), user=Depends(manager_roles)):
    return await transition(repos, change_id, ChangeState.REJECTED, user, "reject")


@router.post("/{change_id}/implement")
async def implement_change(change_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await transition(repos, change_id, ChangeState.IMPLEMENTED, user, "implement")


@router.post("/{change_id}/close")
async def close_change(change_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await transition(repos, change_id, ChangeState.CLOSED, user, "close")


@router.post("/{change_id}/work-notes")
async def add_change_note(change_id: str, payload: NoteRequest, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.changes, change_id, "Change")
    notes = list(before.get("work_notes", []))
    notes.append(WorkNote(author_id=user["id"], note=payload.note).model_dump(mode="json"))
    return await patch_record(repos.changes, repos, change_id, {"work_notes": notes}, "change", user["id"], "work_note")
