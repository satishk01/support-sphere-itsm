from typing import Any, Type

from fastapi import HTTPException
from pydantic import BaseModel

from app.domain.query import query_spec
from app.services.workflow import audit, notify_ticket_change, refresh_sla_instances


async def list_records(repo, user: dict, filters: dict[str, Any] | None, page: int, page_size: int, sort: str | None, q: str | None, scope_end_users: bool = True):
    final_filters = dict(filters or {})
    roles = set(user.get("roles", []))
    if scope_end_users and not roles.intersection({"agent", "manager", "admin"}):
        final_filters["requester_id"] = user["id"]
    spec = query_spec(page=page, page_size=page_size, sort=sort, q=q, filters=final_filters)
    return await repo.list(spec)


async def get_or_404(repo, item_id: str, label: str = "Record") -> dict:
    item = await repo.get(item_id)
    if not item:
        raise HTTPException(404, f"{label} not found")
    return item


async def create_record(repo, repos, model: Type[BaseModel], payload: dict, record_type: str, actor_id: str, extra: dict | None = None) -> dict:
    data = dict(payload)
    if extra:
        data.update(extra)
    obj = model(**data)
    item = obj.model_dump(mode="json")
    created = await repo.create(item)
    await audit(repos, record_type, created["id"], actor_id, "create", None, created)
    return created


async def patch_record(repo, repos, item_id: str, patch: dict, record_type: str, actor_id: str, action: str = "update") -> dict:
    before = await get_or_404(repo, item_id)
    clean_patch = {k: v for k, v in patch.items() if v is not None or k in before}
    merged = dict(before)
    merged.update(clean_patch)
    if "sla_instances" in merged:
        merged["sla_instances"] = refresh_sla_instances(merged)
    updated = await repo.update(item_id, clean_patch)
    if updated and "sla_instances" in merged and merged["sla_instances"] != before.get("sla_instances"):
        updated = await repo.update(item_id, {"sla_instances": merged["sla_instances"]})
    await audit(repos, record_type, item_id, actor_id, action, before, updated or merged)
    await notify_ticket_change(repos, record_type, before, updated or merged, actor_id)
    return updated or merged
