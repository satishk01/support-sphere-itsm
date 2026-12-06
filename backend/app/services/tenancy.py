from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any

from app.domain.models import Tenant
from app.domain.query import Filter, QuerySpec, query_spec

TENANT_CONTEXT: ContextVar[str] = ContextVar("tenant_context", default="default")
UNSCOPED_COLLECTIONS = {"tenants"}
DEFAULT_TENANT_SLUG = "default"


def current_tenant() -> str:
    return TENANT_CONTEXT.get() or DEFAULT_TENANT_SLUG


def set_current_tenant(tenant_id: str | None) -> str:
    tenant = tenant_id or DEFAULT_TENANT_SLUG
    TENANT_CONTEXT.set(tenant)
    return tenant


@asynccontextmanager
async def tenant_scope(tenant_id: str | None):
    token = TENANT_CONTEXT.set(tenant_id or DEFAULT_TENANT_SLUG)
    try:
        yield TENANT_CONTEXT.get()
    finally:
        TENANT_CONTEXT.reset(token)


class TenantScopedRepository:
    def __init__(self, repo, collection: str):
        self.repo = repo
        self.collection = collection

    @property
    def scoped(self) -> bool:
        return self.collection not in UNSCOPED_COLLECTIONS

    def check_tenant(self, item: dict[str, Any] | None) -> dict[str, Any] | None:
        if not item or not self.scoped:
            return item
        return item if item.get("tenant_id", DEFAULT_TENANT_SLUG) == current_tenant() else None

    async def create(self, item: dict[str, Any]) -> dict[str, Any]:
        if self.scoped:
            item = dict(item)
            item["tenant_id"] = item.get("tenant_id") or current_tenant()
            if item["tenant_id"] != current_tenant():
                raise PermissionError("Cannot create a record in another tenant")
        return await self.repo.create(item)

    async def get(self, item_id: str) -> dict[str, Any] | None:
        return self.check_tenant(await self.repo.get(item_id))

    async def list(self, spec: QuerySpec):
        if not self.scoped:
            return await self.repo.list(spec)
        scoped_spec = spec.model_copy(deep=True)
        scoped_spec.filters.append(Filter(field="tenant_id", op="eq", value=current_tenant()))
        return await self.repo.list(scoped_spec)

    async def update(self, item_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if self.scoped:
            existing = await self.get(item_id)
            if not existing:
                return None
            if "tenant_id" in patch and patch["tenant_id"] != current_tenant():
                raise PermissionError("Cannot move a record to another tenant")
        return await self.repo.update(item_id, patch)

    async def delete(self, item_id: str) -> bool:
        if self.scoped and not await self.get(item_id):
            return False
        return await self.repo.delete(item_id)


class TenantScopedContainer:
    def __init__(self, container):
        self.container = container
        self._cache: dict[str, TenantScopedRepository] = {}

    def __getattr__(self, name: str):
        repo = getattr(self.container, name)
        if name not in self._cache:
            self._cache[name] = TenantScopedRepository(repo, name)
        return self._cache[name]


def scoped_repositories(container) -> TenantScopedContainer:
    return TenantScopedContainer(container)


async def find_tenant(repos, identifier: str | None) -> dict[str, Any]:
    value = (identifier or DEFAULT_TENANT_SLUG).strip().lower()
    page = await repos.tenants.list(query_spec(filters={"slug": value}, page_size=1))
    if page.items:
        return page.items[0]
    tenant = await repos.tenants.get(value)
    if tenant:
        return tenant
    raise LookupError(f"Tenant '{value}' was not found")


async def tenant_ids(repos) -> list[str]:
    tenants = await repos.tenants.list(query_spec(filters={"active": True}, page_size=200))
    ids = [x["id"] for x in tenants.items]
    return ids or [DEFAULT_TENANT_SLUG]


async def ensure_tenant_foundation(repos) -> dict[str, Any]:
    existing = await repos.tenants.list(query_spec(filters={"slug": DEFAULT_TENANT_SLUG}, page_size=1))
    tenant = existing.items[0] if existing.items else await repos.tenants.create(Tenant(id=DEFAULT_TENANT_SLUG, name="Default Workspace", slug=DEFAULT_TENANT_SLUG, plan="enterprise").model_dump(mode="json"))

    for name, repo in vars(repos).items():
        if name == "tenants" or not hasattr(repo, "list"):
            continue
        page = 1
        while True:
            result = await repo.list(query_spec(page=page, page_size=200))
            for item in result.items:
                patch = {}
                if not item.get("tenant_id"):
                    patch["tenant_id"] = tenant["id"]
                if name == "users" and item.get("email") == "admin@example.com" and not item.get("platform_admin"):
                    patch["platform_admin"] = True
                if patch:
                    await repo.update(item["id"], patch)
            if len(result.items) < result.page_size:
                break
            page += 1
    return tenant
