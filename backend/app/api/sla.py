from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import admin_roles, get_repos
from app.domain.enums import Priority
from app.domain.models import SLADefinition
from app.services.workflow import audit

router = APIRouter(prefix="/sla-definitions", tags=["sla"])


class SLAIn(BaseModel):
    name: str
    applies_to_type: str = "incident"
    priority: Priority
    response_minutes: int
    resolution_minutes: int
    conditions: dict = {}
    schedule_id: str | None = None
    business_hours: bool = False
    active: bool = True


class SLAPatch(BaseModel):
    name: str | None = None
    applies_to_type: str | None = None
    priority: Priority | None = None
    response_minutes: int | None = None
    resolution_minutes: int | None = None
    conditions: dict | None = None
    schedule_id: str | None = None
    business_hours: bool | None = None
    active: bool | None = None


@router.get("")
async def list_slas(page: int = 1, page_size: int = 50, sort: str | None = None, q: str | None = None, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await list_records(repos.sla_definitions, user, {}, page, page_size, sort, q, scope_end_users=False)


@router.post("", status_code=201)
async def create_sla(payload: SLAIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    obj = SLADefinition(**payload.model_dump())
    created = await repos.sla_definitions.create(obj.model_dump(mode="json"))
    await audit(repos, "sla_definition", created["id"], user["id"], "create", None, created)
    return created


@router.get("/{sla_id}")
async def get_sla(sla_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await get_or_404(repos.sla_definitions, sla_id, "SLA definition")


@router.patch("/{sla_id}")
async def patch_sla(sla_id: str, payload: SLAPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.sla_definitions, sla_id, "SLA definition")
    return await patch_record(repos.sla_definitions, repos, sla_id, payload.model_dump(exclude_unset=True, mode="json"), "sla_definition", user["id"])


@router.delete("/{sla_id}")
async def delete_sla(sla_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    before = await get_or_404(repos.sla_definitions, sla_id, "SLA definition")
    updated = await repos.sla_definitions.update(sla_id, {"active": False})
    await audit(repos, "sla_definition", sla_id, user["id"], "retire", before, updated)
    return {"ok": True}
