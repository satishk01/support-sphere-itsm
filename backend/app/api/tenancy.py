import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr

from app.api.crud import get_or_404
from app.api.deps import admin_roles, get_current_user, get_repos, platform_admin, user_out
from app.domain.enums import Role
from app.domain.models import Tenant, User
from app.domain.query import query_spec
from app.services.security import hash_password
from app.services.tenancy import current_tenant, find_tenant, tenant_scope
from app.services.workflow import audit

router = APIRouter(prefix="/tenants", tags=["tenants"])


class TenantIn(BaseModel):
    name: str
    slug: str
    plan: str = "standard"
    status: str = "active"
    billing_email: EmailStr | None = None
    seats: int = 25
    settings: dict = {}
    active: bool = True
    admin_name: str | None = None
    admin_email: EmailStr | None = None
    admin_password: str | None = None


class TenantPatch(BaseModel):
    name: str | None = None
    plan: str | None = None
    status: str | None = None
    billing_email: EmailStr | None = None
    seats: int | None = None
    settings: dict | None = None
    active: bool | None = None


class TenantUserIn(BaseModel):
    name: str
    email: EmailStr
    password: str
    roles: list[Role] = [Role.ADMIN]


def clean_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", value.lower()).strip("-")
    if not slug:
        raise HTTPException(400, "Tenant slug is invalid")
    return slug


@router.get("")
async def list_tenants(page: int = 1, page_size: int = 25, q: str | None = None, repos=Depends(get_repos), admin=Depends(platform_admin)):
    return await repos.tenants.list(query_spec(page=page, page_size=page_size, q=q))


@router.post("", status_code=201)
async def create_tenant(payload: TenantIn, repos=Depends(get_repos), admin=Depends(platform_admin)):
    slug = clean_slug(payload.slug)
    existing = await repos.tenants.list(query_spec(filters={"slug": slug}, page_size=1))
    if existing.items:
        raise HTTPException(409, "Tenant slug is already in use")
    data = payload.model_dump(mode="json", exclude={"admin_name", "admin_email", "admin_password"})
    data["slug"] = slug
    tenant = await repos.tenants.create(Tenant(**data).model_dump(mode="json"))
    await audit(repos, "tenant", tenant["id"], admin["id"], "create", None, tenant)

    admin_user = None
    if payload.admin_email:
        if not payload.admin_name or not payload.admin_password:
            raise HTTPException(400, "admin_name and admin_password are required when admin_email is supplied")
        async with tenant_scope(tenant["id"]):
            user = User(
                name=payload.admin_name,
                email=payload.admin_email.lower(),
                roles=[Role.ADMIN],
                hashed_password=hash_password(payload.admin_password),
            )
            admin_user = await repos.users.create(user.model_dump(mode="json"))
            await audit(repos, "user", admin_user["id"], admin["id"], "create", None, user_out(admin_user))
    return {"tenant": tenant, "admin_user": user_out(admin_user) if admin_user else None}


@router.get("/current")
async def get_current_tenant(repos=Depends(get_repos), user=Depends(get_current_user)):
    try:
        return await find_tenant(repos, current_tenant())
    except LookupError:
        raise HTTPException(404, "Tenant not found")


@router.get("/{tenant_id}")
async def get_tenant(tenant_id: str, repos=Depends(get_repos), admin=Depends(platform_admin)):
    return await get_or_404(repos.tenants, tenant_id, "Tenant")


@router.patch("/{tenant_id}")
async def patch_tenant(tenant_id: str, payload: TenantPatch, repos=Depends(get_repos), admin=Depends(platform_admin)):
    before = await get_or_404(repos.tenants, tenant_id, "Tenant")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    updated = await repos.tenants.update(tenant_id, patch)
    await audit(repos, "tenant", tenant_id, admin["id"], "update", before, updated)
    return updated


@router.post("/{tenant_id}/users", status_code=201)
async def create_tenant_user(tenant_id: str, payload: TenantUserIn, repos=Depends(get_repos), admin=Depends(platform_admin)):
    tenant = await get_or_404(repos.tenants, tenant_id, "Tenant")
    async with tenant_scope(tenant["id"]):
        existing = await repos.users.list(query_spec(filters={"email": payload.email.lower()}, page_size=1))
        if existing.items:
            raise HTTPException(409, "Email is already registered in this tenant")
        seats = int(tenant.get("seats") or 0)
        if seats > 0:
            active_users = await repos.users.list(query_spec(filters={"active": True}, page_size=1))
            if active_users.total >= seats:
                raise HTTPException(402, f"Tenant seat limit of {seats} reached")
        user = User(name=payload.name, email=payload.email.lower(), roles=payload.roles, hashed_password=hash_password(payload.password))
        created = await repos.users.create(user.model_dump(mode="json"))
        await audit(repos, "user", created["id"], admin["id"], "create", None, user_out(created))
    return user_out(created)


@router.get("/{tenant_id}/usage")
async def tenant_usage(tenant_id: str, repos=Depends(get_repos), admin=Depends(platform_admin)):
    tenant = await get_or_404(repos.tenants, tenant_id, "Tenant")
    async with tenant_scope(tenant["id"]):
        collections = {
            "users": repos.users,
            "groups": repos.groups,
            "incidents": repos.incidents,
            "requests": repos.requests,
            "changes": repos.changes,
            "problems": repos.problems,
            "cis": repos.cis,
            "assets": repos.assets,
            "kb_articles": repos.kb_articles,
        }
        counts = {}
        for name, repo in collections.items():
            result = await repo.list(query_spec(page_size=1))
            counts[name] = result.total
    seats = int(tenant.get("seats") or 0)
    return {"tenant": tenant, "counts": counts, "seats_used": counts["users"], "seat_limit": seats, "seat_utilization": round(counts["users"] / seats, 3) if seats else None}


@router.get("/{tenant_id}/onboarding")
async def tenant_onboarding(tenant_id: str, repos=Depends(get_repos), admin=Depends(platform_admin)):
    tenant = await get_or_404(repos.tenants, tenant_id, "Tenant")
    async with tenant_scope(tenant["id"]):
        async def count(repo) -> int:
            return (await repo.list(query_spec(page_size=1))).total

        checks = [
            {"key": "admin_user", "label": "Administrator account created", "complete": await count(repos.users) > 0},
            {"key": "groups", "label": "Assignment groups configured", "complete": await count(repos.groups) > 0},
            {"key": "catalog", "label": "Catalog items published", "complete": await count(repos.catalog_items) > 0},
            {"key": "sla", "label": "SLA definitions configured", "complete": await count(repos.sla_definitions) > 0},
            {"key": "integrations", "label": "Integration endpoints configured", "complete": await count(repos.integration_endpoints) > 0},
            {"key": "records", "label": "First ticket created", "complete": await count(repos.incidents) + await count(repos.requests) > 0},
        ]
    completed = sum(1 for c in checks if c["complete"])
    return {"tenant": tenant, "checks": checks, "completed": completed, "total": len(checks)}


ALL_COLLECTIONS = [
    "users", "groups", "incidents", "requests", "requested_items", "catalog_items", "problems", "changes", "cis", "kb_articles",
    "sla_definitions", "services", "service_offerings", "vendors", "contracts", "assets", "tasks", "approvals", "audit_entries",
    "notifications", "activity_entries", "saved_views", "schedules", "outages", "maintenance_windows", "assignment_rules",
    "skills", "shifts", "surveys", "survey_responses", "improvements", "releases", "discovery_sources", "discovered_resources",
    "discovery_runs", "alerts", "workflow_rules", "approval_flows", "report_definitions", "integration_endpoints",
]


@router.get("/{tenant_id}/export")
async def export_tenant(tenant_id: str, repos=Depends(get_repos), admin=Depends(platform_admin)):
    tenant = await get_or_404(repos.tenants, tenant_id, "Tenant")
    data: dict[str, list] = {}
    async with tenant_scope(tenant["id"]):
        for name in ALL_COLLECTIONS:
            repo = getattr(repos, name, None)
            if repo is None:
                continue
            items: list[dict] = []
            page = 1
            while True:
                result = await repo.list(query_spec(page=page, page_size=200))
                items.extend(result.items)
                if len(result.items) < 200:
                    break
                page += 1
            data[name] = items
    return {"tenant": tenant, "collections": data}


@router.post("/{tenant_id}/import")
async def import_tenant(tenant_id: str, payload: dict, repos=Depends(get_repos), admin=Depends(platform_admin)):
    tenant = await get_or_404(repos.tenants, tenant_id, "Tenant")
    collections = payload.get("collections") or {}
    stats: dict[str, dict] = {}
    async with tenant_scope(tenant["id"]):
        for name, records in collections.items():
            if name not in ALL_COLLECTIONS:
                continue
            repo = getattr(repos, name, None)
            if repo is None:
                continue
            created = updated = 0
            for record in records:
                record_id = record.get("id")
                if record_id and await repo.get(record_id):
                    await repo.update(record_id, record)
                    updated += 1
                else:
                    await repo.create(record)
                    created += 1
            stats[name] = {"created": created, "updated": updated}
    await audit(repos, "tenant", tenant_id, admin["id"], "import", None, {"stats": stats})
    return {"tenant_id": tenant_id, "stats": stats}
