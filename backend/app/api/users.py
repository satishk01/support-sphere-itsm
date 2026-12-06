from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr

from app.api.crud import get_or_404, list_records
from app.api.deps import admin_roles, agent_roles, get_repos, user_out
from app.domain.enums import GroupType, Role
from app.domain.models import Group, User
from app.domain.query import query_spec
from app.services.security import hash_password
from app.services.workflow import audit

router = APIRouter(tags=["users-groups"])


class UserCreate(BaseModel):
    name: str
    email: EmailStr
    password: str
    roles: list[Role] = [Role.END_USER]
    group_ids: list[str] = []
    title: str | None = None
    department: str | None = None
    manager_id: str | None = None
    location: str | None = None
    phone: str | None = None
    active: bool = True


class UserPatch(BaseModel):
    name: str | None = None
    email: EmailStr | None = None
    password: str | None = None
    roles: list[Role] | None = None
    group_ids: list[str] | None = None
    title: str | None = None
    department: str | None = None
    manager_id: str | None = None
    location: str | None = None
    phone: str | None = None
    active: bool | None = None


class GroupIn(BaseModel):
    name: str
    type: GroupType = GroupType.ASSIGNMENT
    member_ids: list[str] = []
    active: bool = True


class GroupPatch(BaseModel):
    name: str | None = None
    type: GroupType | None = None
    member_ids: list[str] | None = None
    active: bool | None = None


@router.get("/users")
async def list_users(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, active: bool | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    result = await list_records(repos.users, user, {"active": active}, page, page_size, sort, q, scope_end_users=False)
    result.items = [user_out(x) for x in result.items]
    return result


@router.post("/users", status_code=201)
async def create_user(payload: UserCreate, repos=Depends(get_repos), admin=Depends(admin_roles)):
    existing = await repos.users.list(query_spec(filters={"email": payload.email.lower()}, page_size=1))
    if existing.items:
        raise HTTPException(409, "Email is already registered")
    obj = User(**payload.model_dump(exclude={"password", "email"}), email=payload.email.lower(), hashed_password=hash_password(payload.password))
    created = await repos.users.create(obj.model_dump(mode="json"))
    await audit(repos, "user", created["id"], admin["id"], "create", None, user_out(created))
    return user_out(created)


@router.get("/users/{user_id}")
async def get_user(user_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return user_out(await get_or_404(repos.users, user_id, "User"))


@router.patch("/users/{user_id}")
async def patch_user(user_id: str, payload: UserPatch, repos=Depends(get_repos), admin=Depends(admin_roles)):
    before = await get_or_404(repos.users, user_id, "User")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    if patch.get("password"):
        patch["hashed_password"] = hash_password(patch.pop("password"))
    if patch.get("email"):
        patch["email"] = patch["email"].lower()
    updated = await repos.users.update(user_id, patch)
    await audit(repos, "user", user_id, admin["id"], "update", user_out(before), user_out(updated))
    return user_out(updated)


@router.delete("/users/{user_id}")
async def delete_user(user_id: str, repos=Depends(get_repos), admin=Depends(admin_roles)):
    before = await get_or_404(repos.users, user_id, "User")
    updated = await repos.users.update(user_id, {"active": False})
    await audit(repos, "user", user_id, admin["id"], "deactivate", user_out(before), user_out(updated))
    return {"ok": True}


@router.get("/groups")
async def list_groups(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.groups, user, {}, page, page_size, sort, q, scope_end_users=False)


@router.post("/groups", status_code=201)
async def create_group(payload: GroupIn, repos=Depends(get_repos), admin=Depends(admin_roles)):
    obj = Group(**payload.model_dump())
    created = await repos.groups.create(obj.model_dump(mode="json"))
    await audit(repos, "group", created["id"], admin["id"], "create", None, created)
    return created


@router.get("/groups/{group_id}")
async def get_group(group_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.groups, group_id, "Group")


@router.patch("/groups/{group_id}")
async def patch_group(group_id: str, payload: GroupPatch, repos=Depends(get_repos), admin=Depends(admin_roles)):
    before = await get_or_404(repos.groups, group_id, "Group")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    updated = await repos.groups.update(group_id, patch)
    await audit(repos, "group", group_id, admin["id"], "update", before, updated)
    return updated


@router.delete("/groups/{group_id}")
async def delete_group(group_id: str, repos=Depends(get_repos), admin=Depends(admin_roles)):
    before = await get_or_404(repos.groups, group_id, "Group")
    updated = await repos.groups.update(group_id, {"active": False})
    await audit(repos, "group", group_id, admin["id"], "deactivate", before, updated)
    return {"ok": True}
