from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import agent_roles, get_current_user, get_repos
from app.domain.enums import Impact, IncidentState, Urgency
from app.domain.models import Incident, WorkNote
from app.domain.query import NULL_FILTER, query_spec
from app.services.workflow import apply_assignment_rules, audit, calculate_priority, create_sla_instances, next_number, refresh_sla_instances

router = APIRouter(prefix="/incidents", tags=["incidents"])


class IncidentCreate(BaseModel):
    subject: str
    description: str = ""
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
    related_incident_ids: list[str] = []
    watch_user_ids: list[str] = []
    assignee_id: str | None = None
    assignment_group_id: str | None = None


class IncidentPatch(BaseModel):
    subject: str | None = None
    description: str | None = None
    state: IncidentState | None = None
    impact: Impact | None = None
    urgency: Urgency | None = None
    category: str | None = None
    subcategory: str | None = None
    ci_id: str | None = None
    service_id: str | None = None
    service_offering_id: str | None = None
    contact_channel: str | None = None
    location: str | None = None
    parent_incident_id: str | None = None
    related_incident_ids: list[str] | None = None
    watch_user_ids: list[str] | None = None
    outage_id: str | None = None
    commander_id: str | None = None
    communication_plan: dict | None = None
    post_incident_review: str | None = None
    assignee_id: str | None = None
    assignment_group_id: str | None = None
    resolution_notes: str | None = None
    close_code: str | None = None


class AssignRequest(BaseModel):
    assignee_id: str | None = None
    assignment_group_id: str | None = None


class ResolveRequest(BaseModel):
    resolution_notes: str
    close_code: str = "solved"


class NoteRequest(BaseModel):
    note: str


async def visible_incident(repos, item_id: str, user: dict):
    item = await get_or_404(repos.incidents, item_id, "Incident")
    roles = set(user.get("roles", []))
    if not roles.intersection({"agent", "manager", "admin"}) and item.get("requester_id") != user["id"]:
        raise HTTPException(403, "You can only access your own incidents")
    return item


@router.get("")
async def list_incidents(
    page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None,
    state: str | None = None, priority: str | None = None, assignee_id: str | None = None,
    assignment_group_id: str | None = None, impact: str | None = None, urgency: str | None = None,
    category: str | None = None, major: bool = False,
    open: bool = False, unassigned: bool = False,
    repos=Depends(get_repos), user=Depends(get_current_user),
):
    filters = {"state": state, "priority": priority, "assignee_id": assignee_id, "assignment_group_id": assignment_group_id, "impact": impact, "urgency": urgency, "category": category, "active": True}
    if major:
        filters["major"] = True
    if open and not state:
        filters["state"] = ["new", "triage", "in_progress", "on_hold"]
    if unassigned:
        filters["assignee_id"] = NULL_FILTER
    return await list_records(repos.incidents, user, filters, page, page_size, sort, q)


@router.post("", status_code=201)
async def create_incident(payload: IncidentCreate, repos=Depends(get_repos), user=Depends(get_current_user)):
    priority = calculate_priority(payload.impact, payload.urgency)
    obj = Incident(
        **payload.model_dump(),
        number=await next_number(repos.incidents, "INC"),
        priority=priority,
        requester_id=user["id"],
    )
    item = obj.model_dump(mode="json")
    await apply_assignment_rules(repos, "incident", item)
    item["sla_instances"] = await create_sla_instances(repos, "incident", item["priority"], item)
    created = await repos.incidents.create(item)
    await audit(repos, "incident", created["id"], user["id"], "create", None, created)
    return created


@router.get("/{incident_id}")
async def get_incident(incident_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = await visible_incident(repos, incident_id, user)
    refreshed = refresh_sla_instances(item)
    if refreshed != item.get("sla_instances"):
        item = await repos.incidents.update(incident_id, {"sla_instances": refreshed})
    return item


@router.patch("/{incident_id}")
async def patch_incident(incident_id: str, payload: IncidentPatch, repos=Depends(get_repos), user=Depends(get_current_user)):
    before = await visible_incident(repos, incident_id, user)
    roles = set(user.get("roles", []))
    if not roles.intersection({"agent", "manager", "admin"}):
        raise HTTPException(403, "Only agents can update incidents")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    impact = patch.get("impact", before.get("impact"))
    urgency = patch.get("urgency", before.get("urgency"))
    if "impact" in patch or "urgency" in patch:
        patch["priority"] = calculate_priority(impact, urgency)
    return await patch_record(repos.incidents, repos, incident_id, patch, "incident", user["id"])


@router.delete("/{incident_id}")
async def delete_incident(incident_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.incidents, incident_id, "Incident")
    updated = await repos.incidents.update(incident_id, {"active": False})
    await audit(repos, "incident", incident_id, user["id"], "retire", before, updated)
    return {"ok": True}


@router.post("/{incident_id}/assign")
async def assign_incident(incident_id: str, payload: AssignRequest, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.incidents, incident_id, "Incident")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    patch["state"] = IncidentState.IN_PROGRESS.value
    return await patch_record(repos.incidents, repos, incident_id, patch, "incident", user["id"], "assign")


@router.post("/{incident_id}/resolve")
async def resolve_incident(incident_id: str, payload: ResolveRequest, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.incidents, incident_id, "Incident")
    patch = {"state": IncidentState.RESOLVED.value, "resolution_notes": payload.resolution_notes, "close_code": payload.close_code}
    return await patch_record(repos.incidents, repos, incident_id, patch, "incident", user["id"], "resolve")


@router.post("/{incident_id}/reopen")
async def reopen_incident(incident_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    before = await visible_incident(repos, incident_id, user)
    if before.get("state") not in {"resolved", "closed"}:
        raise HTTPException(400, "Only resolved or closed incidents can be reopened")
    patch = {"state": IncidentState.IN_PROGRESS.value, "reopen_count": int(before.get("reopen_count", 0)) + 1}
    return await patch_record(repos.incidents, repos, incident_id, patch, "incident", user["id"], "reopen")


class MajorIncidentRequest(BaseModel):
    commander_id: str | None = None
    communication_plan: dict = {}


@router.post("/{incident_id}/promote-major")
async def promote_major_incident(incident_id: str, payload: MajorIncidentRequest, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.incidents, incident_id, "Incident")
    patch = {
        "major": True,
        "major_state": "active",
        "priority": "1",
        "impact": "high",
        "urgency": "high",
        "commander_id": payload.commander_id or user["id"],
        "communication_plan": payload.communication_plan,
    }
    updated = await patch_record(repos.incidents, repos, incident_id, patch, "incident", user["id"], "major_incident")
    children = await repos.incidents.list(query_spec(filters={"parent_incident_id": incident_id, "active": True}, page_size=200))
    return {"incident": updated, "children": children.items}


@router.post("/{incident_id}/demote-major")
async def demote_major_incident(incident_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await patch_record(repos.incidents, repos, incident_id, {"major": False, "major_state": "closed"}, "incident", user["id"], "major_incident_closed")


class LinkIncidentRequest(BaseModel):
    related_incident_id: str
    parent: bool = False


@router.post("/{incident_id}/link-incident")
async def link_related_incident(incident_id: str, payload: LinkIncidentRequest, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.incidents, incident_id, "Incident")
    related = await get_or_404(repos.incidents, payload.related_incident_id, "Related incident")
    if payload.parent:
        patch = {"parent_incident_id": incident_id}
        updated_related = await patch_record(repos.incidents, repos, related["id"], patch, "incident", user["id"], "linked_parent")
        return updated_related
    ids = list(dict.fromkeys([*before.get("related_incident_ids", []), related["id"]]))
    return await patch_record(repos.incidents, repos, incident_id, {"related_incident_ids": ids}, "incident", user["id"], "linked_incident")


class WatchRequest(BaseModel):
    user_id: str
    watch: bool = True


@router.post("/{incident_id}/watch")
async def watch_incident(incident_id: str, payload: WatchRequest, repos=Depends(get_repos), user=Depends(get_current_user)):
    before = await visible_incident(repos, incident_id, user)
    watchers = set(before.get("watch_user_ids", []))
    if payload.watch:
        watchers.add(payload.user_id)
    else:
        watchers.discard(payload.user_id)
    return await patch_record(repos.incidents, repos, incident_id, {"watch_user_ids": sorted(watchers)}, "incident", user["id"], "watch")


@router.post("/{incident_id}/work-notes")
async def add_work_note(incident_id: str, payload: NoteRequest, repos=Depends(get_repos), user=Depends(get_current_user)):
    before = await visible_incident(repos, incident_id, user)
    notes = list(before.get("work_notes", []))
    notes.append(WorkNote(author_id=user["id"], note=payload.note).model_dump(mode="json"))
    return await patch_record(repos.incidents, repos, incident_id, {"work_notes": notes}, "incident", user["id"], "work_note")
