from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.domain.enums import Role
from app.services.security import decode_token
from app.services.tenancy import set_current_tenant

bearer = HTTPBearer(auto_error=False)


def get_repos(request: Request):
    return request.app.state.repos


def get_raw_repos(request: Request):
    return request.app.state.raw_repos


def user_out(user: dict) -> dict:
    result = dict(user)
    result.pop("hashed_password", None)
    return result


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    settings: Settings = Depends(get_settings),
):
    if not credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_token(credentials.credentials, settings)
        if payload.get("type") != "access":
            raise ValueError("Wrong token type")
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    repos = get_raw_repos(request)
    user = await repos.users.get(payload.get("sub", ""))
    if not user or not user.get("active", True):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found or inactive")
    set_current_tenant(user.get("tenant_id") or payload.get("tenant_id"))
    return user


def require_roles(*roles: Role):
    async def checker(user=Depends(get_current_user)):
        user_roles = set(user.get("roles", []))
        allowed = {str(r) for r in roles}
        if not user_roles.intersection(allowed):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
        return user
    return checker


async def platform_admin(user=Depends(get_current_user)):
    if not user.get("platform_admin"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform administrator permissions required")
    return user


agent_roles = require_roles(Role.AGENT, Role.MANAGER, Role.ADMIN)
manager_roles = require_roles(Role.MANAGER, Role.ADMIN)
admin_roles = require_roles(Role.ADMIN)


def scoped_filters(user: dict, base: dict | None = None) -> dict:
    filters = dict(base or {})
    roles = set(user.get("roles", []))
    if roles == {Role.END_USER} or (Role.END_USER in roles and not roles.intersection({Role.AGENT, Role.MANAGER, Role.ADMIN})):
        filters["requester_id"] = user["id"]
    return filters
