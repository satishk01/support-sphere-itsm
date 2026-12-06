from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.crud import get_or_404, list_records
from app.api.deps import admin_roles, agent_roles, get_current_user, get_repos
from app.domain.enums import OutageState, ServiceType
from app.domain.models import Asset, AssignmentRule, Contract, MaintenanceWindow, Outage, Service, ServiceOffering, Shift, Skill, Vendor
from app.domain.query import query_spec
from app.services.workflow import audit, emit_event

router = APIRouter(tags=["services-assets"])


class ServiceIn(BaseModel):
    name: str
    description: str = ""
    type: ServiceType = ServiceType.BUSINESS
    owner_id: str | None = None
    operational_status: str = "operational"
    active: bool = True


class ServicePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    type: ServiceType | None = None
    owner_id: str | None = None
    operational_status: str | None = None
    active: bool | None = None


@router.get("/services")
async def list_services(page: int = 1, page_size: int = 50, q: str | None = None, type: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.services, user, {"type": type, "active": True}, page, page_size, "-created_at", q, scope_end_users=False)


@router.post("/services", status_code=201)
async def create_service(payload: ServiceIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    item = Service(**payload.model_dump())
    created = await repos.services.create(item.model_dump(mode="json"))
    await audit(repos, "service", created["id"], user["id"], "create", None, created)
    return created


@router.get("/services/{service_id}")
async def get_service(service_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.services, service_id, "Service")


@router.patch("/services/{service_id}")
async def patch_service(service_id: str, payload: ServicePatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.services, service_id, "Service")
    updated = await repos.services.update(service_id, payload.model_dump(exclude_unset=True, mode="json"))
    await audit(repos, "service", service_id, user["id"], "update", before, updated)
    return updated


class OfferingIn(BaseModel):
    service_id: str
    name: str
    description: str = ""
    tier: str = "standard"
    price: float | None = None
    commitment: str | None = None
    active: bool = True


class OfferingPatch(BaseModel):
    service_id: str | None = None
    name: str | None = None
    description: str | None = None
    tier: str | None = None
    price: float | None = None
    commitment: str | None = None
    active: bool | None = None


@router.get("/service-offerings")
async def list_offerings(service_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.service_offerings, user, {"service_id": service_id, "active": True}, page, page_size, "-created_at", None, scope_end_users=False)


@router.post("/service-offerings", status_code=201)
async def create_offering(payload: OfferingIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.services, payload.service_id, "Service")
    item = ServiceOffering(**payload.model_dump())
    created = await repos.service_offerings.create(item.model_dump(mode="json"))
    await audit(repos, "service_offering", created["id"], user["id"], "create", None, created)
    return created


class OutageIn(BaseModel):
    service_id: str | None = None
    ci_id: str | None = None
    incident_id: str | None = None
    title: str
    description: str = ""


@router.get("/outages")
async def list_outages(state: str | None = None, service_id: str | None = None, ci_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    roles = set(user.get("roles", []))
    if not roles.intersection({"agent", "manager", "admin"}):
        state = state or OutageState.ACTIVE.value
    return await repos.outages.list(query_spec(filters={"state": state, "service_id": service_id, "ci_id": ci_id, "active": True}, page=page, page_size=page_size, sort="-started_at"))


@router.post("/outages", status_code=201)
async def create_outage(payload: OutageIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    if not payload.service_id and not payload.ci_id:
        raise HTTPException(400, "service_id or ci_id is required")
    if payload.service_id:
        await get_or_404(repos.services, payload.service_id, "Service")
    if payload.ci_id:
        await get_or_404(repos.cis, payload.ci_id, "CI")
    if payload.incident_id:
        await get_or_404(repos.incidents, payload.incident_id, "Incident")
    item = Outage(**payload.model_dump())
    created = await repos.outages.create(item.model_dump(mode="json"))
    if payload.service_id:
        await repos.services.update(payload.service_id, {"operational_status": "outage"})
    await emit_event(repos, "outage.started", "outage", created["id"], user["id"], payload.model_dump(mode="json"))
    return created


@router.post("/outages/{outage_id}/resolve")
async def resolve_outage(outage_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.outages, outage_id, "Outage")
    updated = await repos.outages.update(outage_id, {"state": OutageState.RESOLVED.value, "resolved_at": datetime.now(timezone.utc).isoformat()})
    if before.get("service_id"):
        await repos.services.update(before["service_id"], {"operational_status": "operational"})
    await audit(repos, "outage", outage_id, user["id"], "resolve", before, updated)
    return updated


class VendorIn(BaseModel):
    name: str
    description: str = ""
    website: str | None = None
    primary_contact: str | None = None
    active: bool = True


class VendorPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    website: str | None = None
    primary_contact: str | None = None
    active: bool | None = None


class ContractIn(BaseModel):
    vendor_id: str | None = None
    name: str
    contract_number: str | None = None
    state: str = "draft"
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    value: float | None = None
    active: bool = True


class ContractPatch(BaseModel):
    vendor_id: str | None = None
    name: str | None = None
    contract_number: str | None = None
    state: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    value: float | None = None
    active: bool | None = None


class AssetIn(BaseModel):
    name: str
    asset_tag: str | None = None
    asset_type: str = "hardware"
    ci_id: str | None = None
    owner_id: str | None = None
    vendor_id: str | None = None
    contract_id: str | None = None
    status: str = "in_stock"
    cost: float | None = None
    purchased_at: datetime | None = None
    active: bool = True


class AssetPatch(BaseModel):
    name: str | None = None
    asset_tag: str | None = None
    asset_type: str | None = None
    ci_id: str | None = None
    owner_id: str | None = None
    vendor_id: str | None = None
    contract_id: str | None = None
    status: str | None = None
    cost: float | None = None
    purchased_at: datetime | None = None
    active: bool | None = None


async def crud_list(repo, user, filters: dict[str, Any], page: int, page_size: int, q: str | None = None):
    return await list_records(repo, user, {**filters, "active": True}, page, page_size, "-created_at", q, scope_end_users=False)


@router.get("/vendors")
async def list_vendors(page: int = 1, page_size: int = 50, q: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await crud_list(repos.vendors, user, {}, page, page_size, q)


@router.post("/vendors", status_code=201)
async def create_vendor(payload: VendorIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.vendors.create(Vendor(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/vendors/{item_id}")
async def patch_vendor(item_id: str, payload: VendorPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.vendors, item_id, "Vendor")
    return await repos.vendors.update(item_id, payload.model_dump(exclude_unset=True, mode="json"))


@router.get("/contracts")
async def list_contracts(vendor_id: str | None = None, state: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await crud_list(repos.contracts, user, {"vendor_id": vendor_id, "state": state}, page, page_size)


@router.post("/contracts", status_code=201)
async def create_contract(payload: ContractIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.contracts.create(Contract(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/contracts/{item_id}")
async def patch_contract(item_id: str, payload: ContractPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.contracts, item_id, "Contract")
    return await repos.contracts.update(item_id, payload.model_dump(exclude_unset=True, mode="json"))


@router.get("/assets")
async def list_assets(status: str | None = None, ci_id: str | None = None, owner_id: str | None = None, page: int = 1, page_size: int = 50, q: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await crud_list(repos.assets, user, {"status": status, "ci_id": ci_id, "owner_id": owner_id}, page, page_size, q)


@router.post("/assets", status_code=201)
async def create_asset(payload: AssetIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.assets.create(Asset(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/assets/{item_id}")
async def patch_asset(item_id: str, payload: AssetPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.assets, item_id, "Asset")
    return await repos.assets.update(item_id, payload.model_dump(exclude_unset=True, mode="json"))


class AssignmentRuleIn(BaseModel):
    name: str
    record_type: str = "incident"
    conditions: dict[str, Any] = {}
    assignment_group_id: str | None = None
    assignee_id: str | None = None
    priority: int = 100
    active: bool = True


class AssignmentRulePatch(BaseModel):
    name: str | None = None
    record_type: str | None = None
    conditions: dict[str, Any] | None = None
    assignment_group_id: str | None = None
    assignee_id: str | None = None
    priority: int | None = None
    active: bool | None = None


@router.get("/assignment-rules")
async def list_assignment_rules(record_type: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.assignment_rules.list(query_spec(filters={"record_type": record_type, "active": True}, page_size=200, sort="priority"))


@router.post("/assignment-rules", status_code=201)
async def create_assignment_rule(payload: AssignmentRuleIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await repos.assignment_rules.create(AssignmentRule(**payload.model_dump()).model_dump(mode="json"))


class SkillIn(BaseModel):
    name: str
    category: str = "General"
    parent_id: str | None = None
    user_ids: list[str] = []
    group_ids: list[str] = []
    active: bool = True


class SkillPatch(BaseModel):
    name: str | None = None
    category: str | None = None
    parent_id: str | None = None
    user_ids: list[str] | None = None
    group_ids: list[str] | None = None
    active: bool | None = None


@router.get("/skills")
async def list_skills(q: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.skills.list(query_spec(filters={"active": True}, page_size=200, q=q))


@router.post("/skills", status_code=201)
async def create_skill(payload: SkillIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await repos.skills.create(Skill(**payload.model_dump()).model_dump(mode="json"))


class ShiftIn(BaseModel):
    name: str
    group_id: str
    member_ids: list[str] = []
    timezone: str = "UTC"
    starts_at: datetime
    ends_at: datetime
    rotation: str = "weekly"
    active: bool = True


class ShiftPatch(BaseModel):
    name: str | None = None
    group_id: str | None = None
    member_ids: list[str] | None = None
    timezone: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    rotation: str | None = None
    active: bool | None = None


@router.get("/shifts")
async def list_shifts(group_id: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.shifts.list(query_spec(filters={"group_id": group_id, "active": True}, page_size=200, sort="starts_at"))


@router.post("/shifts", status_code=201)
async def create_shift(payload: ShiftIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.groups, payload.group_id, "Group")
    return await repos.shifts.create(Shift(**payload.model_dump()).model_dump(mode="json"))


@router.get("/on-call")
async def current_on_call(group_id: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    now = datetime.now(timezone.utc).isoformat()
    shifts = await repos.shifts.list(query_spec(filters={"group_id": group_id, "active": True}, page_size=200))
    current = [s for s in shifts.items if s.get("starts_at", "") <= now <= s.get("ends_at", "")]
    return {"items": current, "total": len(current)}


class MaintenanceWindowIn(BaseModel):
    name: str
    type: str = "maintenance"
    service_id: str | None = None
    ci_id: str | None = None
    starts_at: datetime
    ends_at: datetime
    active: bool = True


class MaintenanceWindowPatch(BaseModel):
    name: str | None = None
    type: str | None = None
    service_id: str | None = None
    ci_id: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    active: bool | None = None


@router.get("/maintenance-windows")
async def list_maintenance_windows(type: str | None = None, ci_id: str | None = None, service_id: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.maintenance_windows.list(query_spec(filters={"type": type, "ci_id": ci_id, "service_id": service_id, "active": True}, page_size=200, sort="starts_at"))


@router.post("/maintenance-windows", status_code=201)
async def create_maintenance_window(payload: MaintenanceWindowIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    if payload.ends_at <= payload.starts_at:
        raise HTTPException(400, "ends_at must be after starts_at")
    return await repos.maintenance_windows.create(MaintenanceWindow(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/maintenance-windows/{window_id}")
async def patch_maintenance_window(window_id: str, payload: MaintenanceWindowPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.maintenance_windows, window_id, "Maintenance window")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    starts_at = patch.get("starts_at") or before.get("starts_at")
    ends_at = patch.get("ends_at") or before.get("ends_at")
    if starts_at and ends_at and str(ends_at) <= str(starts_at):
        raise HTTPException(400, "ends_at must be after starts_at")
    return await repos.maintenance_windows.update(window_id, patch)


@router.delete("/services/{service_id}")
async def delete_service(service_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.services, service_id, "Service")
    updated = await repos.services.update(service_id, {"active": False})
    await audit(repos, "service", service_id, user["id"], "retire", before, updated)
    return {"ok": True}


@router.patch("/service-offerings/{item_id}")
async def patch_offering(item_id: str, payload: OfferingPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.service_offerings, item_id, "Service offering")
    if payload.service_id:
        await get_or_404(repos.services, payload.service_id, "Service")
    updated = await repos.service_offerings.update(item_id, payload.model_dump(exclude_unset=True, mode="json"))
    await audit(repos, "service_offering", item_id, user["id"], "update", before, updated)
    return updated


@router.delete("/service-offerings/{item_id}")
async def delete_offering(item_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.service_offerings, item_id, "Service offering")
    updated = await repos.service_offerings.update(item_id, {"active": False})
    await audit(repos, "service_offering", item_id, user["id"], "retire", before, updated)
    return {"ok": True}


@router.delete("/vendors/{item_id}")
async def delete_vendor(item_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.vendors, item_id, "Vendor")
    return {"ok": await repos.vendors.update(item_id, {"active": False}) is not None}


@router.delete("/contracts/{item_id}")
async def delete_contract(item_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.contracts, item_id, "Contract")
    return {"ok": await repos.contracts.update(item_id, {"active": False}) is not None}


@router.delete("/assets/{item_id}")
async def delete_asset(item_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.assets, item_id, "Asset")
    return {"ok": await repos.assets.update(item_id, {"active": False}) is not None}


@router.delete("/maintenance-windows/{window_id}")
async def delete_maintenance_window(window_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.maintenance_windows, window_id, "Maintenance window")
    return {"ok": await repos.maintenance_windows.update(window_id, {"active": False}) is not None}


@router.patch("/assignment-rules/{item_id}")
async def patch_assignment_rule(item_id: str, payload: AssignmentRulePatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.assignment_rules, item_id, "Assignment rule")
    return await repos.assignment_rules.update(item_id, payload.model_dump(exclude_unset=True, mode="json"))


@router.delete("/assignment-rules/{item_id}")
async def delete_assignment_rule(item_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.assignment_rules, item_id, "Assignment rule")
    return {"ok": await repos.assignment_rules.update(item_id, {"active": False}) is not None}


@router.patch("/skills/{item_id}")
async def patch_skill(item_id: str, payload: SkillPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.skills, item_id, "Skill")
    return await repos.skills.update(item_id, payload.model_dump(exclude_unset=True, mode="json"))


@router.delete("/skills/{item_id}")
async def delete_skill(item_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.skills, item_id, "Skill")
    return {"ok": await repos.skills.update(item_id, {"active": False}) is not None}


@router.patch("/shifts/{item_id}")
async def patch_shift(item_id: str, payload: ShiftPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.shifts, item_id, "Shift")
    if payload.group_id:
        await get_or_404(repos.groups, payload.group_id, "Group")
    return await repos.shifts.update(item_id, payload.model_dump(exclude_unset=True, mode="json"))


@router.delete("/shifts/{item_id}")
async def delete_shift(item_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.shifts, item_id, "Shift")
    return {"ok": await repos.shifts.update(item_id, {"active": False}) is not None}
