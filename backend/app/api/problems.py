from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import agent_roles, get_current_user, get_repos
from app.domain.enums import ProblemState
from app.domain.models import Problem, WorkNote
from app.domain.query import query_spec
from app.services.workflow import audit, next_number

router = APIRouter(prefix="/problems", tags=["problems"])


class ProblemCreate(BaseModel):
    subject: str
    description: str = ""
    incident_ids: list[str] = []
    root_cause: str | None = None
    workaround: str | None = None


class ProblemPatch(BaseModel):
    subject: str | None = None
    description: str | None = None
    state: ProblemState | None = None
    incident_ids: list[str] | None = None
    root_cause: str | None = None
    workaround: str | None = None
    assignee_id: str | None = None
    assignment_group_id: str | None = None


class LinkIncident(BaseModel):
    incident_id: str


class NoteRequest(BaseModel):
    note: str


@router.get("")
async def list_problems(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, state: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.problems, user, {"state": state, "active": True}, page, page_size, sort, q, scope_end_users=False)


@router.post("", status_code=201)
async def create_problem(payload: ProblemCreate, repos=Depends(get_repos), user=Depends(agent_roles)):
    obj = Problem(**payload.model_dump(), number=await next_number(repos.problems, "PRB"), requester_id=user["id"], priority="3")
    created = await repos.problems.create(obj.model_dump(mode="json"))
    await audit(repos, "problem", created["id"], user["id"], "create", None, created)
    return created


@router.get("/candidates")
async def problem_candidates(min_incidents: int = 3, repos=Depends(get_repos), user=Depends(agent_roles)):
    incidents = (await repos.incidents.list(query_spec(filters={"active": True}, page_size=200))).items
    grouped: dict[str, dict] = {}
    for incident in incidents:
        if incident.get("state") in {"closed", "resolved"}:
            continue
        key = f"{incident.get('category', 'uncategorized')}::{incident.get('ci_id') or 'none'}"
        bucket = grouped.setdefault(key, {"category": incident.get("category"), "ci_id": incident.get("ci_id"), "incident_ids": []})
        bucket["incident_ids"].append(incident["id"])
    candidates = sorted(
        [{**bucket, "incident_count": len(bucket["incident_ids"])} for bucket in grouped.values() if len(bucket["incident_ids"]) >= min_incidents],
        key=lambda item: -item["incident_count"],
    )
    return {"items": candidates, "total": len(candidates)}


@router.get("/{problem_id}")
async def get_problem(problem_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.problems, problem_id, "Problem")


@router.patch("/{problem_id}")
async def patch_problem(problem_id: str, payload: ProblemPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.problems, problem_id, "Problem")
    return await patch_record(repos.problems, repos, problem_id, payload.model_dump(exclude_unset=True, mode="json"), "problem", user["id"])


@router.delete("/{problem_id}")
async def delete_problem(problem_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.problems, problem_id, "Problem")
    updated = await repos.problems.update(problem_id, {"active": False})
    await audit(repos, "problem", problem_id, user["id"], "retire", before, updated)
    return {"ok": True}


@router.post("/{problem_id}/link-incident")
async def link_incident(problem_id: str, payload: LinkIncident, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.problems, problem_id, "Problem")
    await get_or_404(repos.incidents, payload.incident_id, "Incident")
    ids = list(dict.fromkeys([*before.get("incident_ids", []), payload.incident_id]))
    return await patch_record(repos.problems, repos, problem_id, {"incident_ids": ids}, "problem", user["id"], "link_incident")


@router.post("/{problem_id}/mark-known-error")
async def mark_known_error(problem_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.problems, problem_id, "Problem")
    return await patch_record(repos.problems, repos, problem_id, {"known_error": True, "state": ProblemState.KNOWN_ERROR.value}, "problem", user["id"], "mark_known_error")


@router.post("/{problem_id}/work-notes")
async def add_problem_note(problem_id: str, payload: NoteRequest, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.problems, problem_id, "Problem")
    notes = list(before.get("work_notes", []))
    notes.append(WorkNote(author_id=user["id"], note=payload.note).model_dump(mode="json"))
    return await patch_record(repos.problems, repos, problem_id, {"work_notes": notes}, "problem", user["id"], "work_note")
