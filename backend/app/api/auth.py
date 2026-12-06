from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr

from app.api.deps import admin_roles, get_current_user, get_raw_repos, get_repos, user_out
from app.config import Settings, get_settings
from app.domain.enums import Role
from app.domain.models import User
from app.domain.query import query_spec
from app.services.security import create_token, decode_token, hash_password, verify_password
from app.services.tenancy import find_tenant, set_current_tenant
from app.services.workflow import audit

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    tenant: str | None = None


class RegisterRequest(BaseModel):
    name: str
    email: EmailStr
    password: str
    roles: list[Role] = [Role.END_USER]
    group_ids: list[str] = []


class RefreshRequest(BaseModel):
    refresh_token: str


def token_response(user: dict, settings: Settings):
    tenant_id = user.get("tenant_id")
    return {
        "access_token": create_token(user["id"], settings, "access", tenant_id),
        "refresh_token": create_token(user["id"], settings, "refresh", tenant_id),
        "token_type": "bearer",
        "user": user_out(user),
        "tenant_id": tenant_id,
    }


@router.post("/login")
async def login(payload: LoginRequest, repos=Depends(get_repos), settings: Settings = Depends(get_settings)):
    try:
        tenant = await find_tenant(repos, payload.tenant)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    if not tenant.get("active", True) or tenant.get("status") in {"suspended", "cancelled"}:
        raise HTTPException(403, "Tenant is not active")
    set_current_tenant(tenant["id"])
    users = await repos.users.list(query_spec(filters={"email": payload.email.lower()}, page_size=1))
    user = users.items[0] if users.items else None
    if not user or not verify_password(payload.password, user.get("hashed_password", "")):
        raise HTTPException(401, "Invalid email or password")
    if not user.get("active", True):
        raise HTTPException(403, "User is inactive")
    return token_response(user, settings)


@router.post("/refresh")
async def refresh(payload: RefreshRequest, request: Request, settings: Settings = Depends(get_settings)):
    try:
        data = decode_token(payload.refresh_token, settings)
        if data.get("type") != "refresh":
            raise ValueError("Wrong token type")
    except Exception:
        raise HTTPException(401, "Invalid refresh token")
    user = await get_raw_repos(request).users.get(data.get("sub", ""))
    if not user or not user.get("active", True):
        raise HTTPException(401, "User not found")
    set_current_tenant(user.get("tenant_id"))
    return token_response(user, settings)


@router.post("/logout")
async def logout(user=Depends(get_current_user)):
    return {"ok": True}


@router.get("/me")
async def me(user=Depends(get_current_user)):
    return user_out(user)


@router.post("/register", status_code=201)
async def register(payload: RegisterRequest, repos=Depends(get_repos), admin=Depends(admin_roles)):
    existing = await repos.users.list(query_spec(filters={"email": payload.email.lower()}, page_size=1))
    if existing.items:
        raise HTTPException(409, "Email is already registered")
    user = User(name=payload.name, email=payload.email.lower(), roles=payload.roles, group_ids=payload.group_ids, hashed_password=hash_password(payload.password))
    created = await repos.users.create(user.model_dump(mode="json"))
    await audit(repos, "user", created["id"], admin["id"], "create", None, user_out(created))
    return user_out(created)
