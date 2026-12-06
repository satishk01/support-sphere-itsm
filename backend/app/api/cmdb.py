from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import agent_roles, get_repos
from app.domain.enums import CIStatus
from app.domain.models import CI
from app.domain.query import query_spec
from app.services.workflow import audit

router = APIRouter(prefix="/cis", tags=["cmdb"])


class RelationshipIn(BaseModel):
    type: str
    target_ci_id: str


class CIIn(BaseModel):
    name: str
    ci_class: str
    attributes: dict = {}
    status: CIStatus = CIStatus.ACTIVE
    owner_id: str | None = None
    relationships: list[RelationshipIn] = []
    active: bool = True


class CIPatch(BaseModel):
    name: str | None = None
    ci_class: str | None = None
    attributes: dict | None = None
    status: CIStatus | None = None
    owner_id: str | None = None
    relationships: list[RelationshipIn] | None = None
    active: bool | None = None


@router.get("")
async def list_cis(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, ci_class: str | None = None, status: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.cis, user, {"ci_class": ci_class, "status": status, "active": True}, page, page_size, sort, q, scope_end_users=False)


@router.post("", status_code=201)
async def create_ci(payload: CIIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    obj = CI(**payload.model_dump())
    created = await repos.cis.create(obj.model_dump(mode="json"))
    await audit(repos, "ci", created["id"], user["id"], "create", None, created)
    return created


@router.get("/{ci_id}")
async def get_ci(ci_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.cis, ci_id, "CI")


@router.patch("/{ci_id}")
async def patch_ci(ci_id: str, payload: CIPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.cis, ci_id, "CI")
    return await patch_record(repos.cis, repos, ci_id, payload.model_dump(exclude_unset=True, mode="json"), "ci", user["id"])


@router.delete("/{ci_id}")
async def delete_ci(ci_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.cis, ci_id, "CI")
    updated = await repos.cis.update(ci_id, {"active": False})
    await audit(repos, "ci", ci_id, user["id"], "retire", before, updated)
    return {"ok": True}


@router.get("/{ci_id}/relationships")
async def get_relationships(ci_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    ci = await get_or_404(repos.cis, ci_id, "CI")
    related = []
    for rel in ci.get("relationships", []):
        target = await repos.cis.get(rel.get("target_ci_id", ""))
        related.append({**rel, "target": target})
    return {"items": related, "total": len(related)}


@router.post("/{ci_id}/relationships")
async def add_relationship(ci_id: str, payload: RelationshipIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    ci = await get_or_404(repos.cis, ci_id, "CI")
    await get_or_404(repos.cis, payload.target_ci_id, "Target CI")
    relationships = list(ci.get("relationships", []))
    rel = payload.model_dump()
    if rel not in relationships:
        relationships.append(rel)
    return await patch_record(repos.cis, repos, ci_id, {"relationships": relationships}, "ci", user["id"], "add_relationship")


@router.get("/{ci_id}/impact")
async def ci_impact(ci_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    ci = await get_or_404(repos.cis, ci_id, "CI")
    incidents = await repos.incidents.list(query_spec(filters={"ci_id": ci_id, "active": True}, page_size=100))
    all_changes = await repos.changes.list(query_spec(filters={"active": True}, page_size=200))
    changes = [c for c in all_changes.items if ci_id in c.get("ci_ids", [])]
    dependents = []
    cis = await repos.cis.list(query_spec(filters={"active": True}, page_size=200))
    for other in cis.items:
        if any(rel.get("target_ci_id") == ci_id for rel in other.get("relationships", [])):
            dependents.append(other)
    return {"ci": ci, "incidents": incidents.items, "changes": changes, "dependent_cis": dependents}
