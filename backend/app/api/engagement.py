from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import admin_roles, agent_roles, get_current_user, get_repos
from app.domain.models import ImprovementInitiative, Release, Survey, SurveyResponse
from app.domain.query import query_spec
from app.services.workflow import audit

router = APIRouter(tags=["engagement-delivery"])


class SurveyIn(BaseModel):
    name: str
    description: str = ""
    scale_min: int = 1
    scale_max: int = 5
    active: bool = True


class SurveyPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    scale_min: int | None = None
    scale_max: int | None = None
    active: bool | None = None


class SurveyResponseIn(BaseModel):
    survey_id: str
    record_type: str | None = None
    record_id: str | None = None
    rating: int = Field(ge=1, le=10)
    comments: str = ""


class ImprovementIn(BaseModel):
    title: str
    description: str = ""
    source_record_type: str | None = None
    source_record_id: str | None = None
    owner_id: str | None = None
    state: str = "proposed"
    priority: str | None = None
    due_at: datetime | None = None
    active: bool = True


class ImprovementPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    source_record_type: str | None = None
    source_record_id: str | None = None
    owner_id: str | None = None
    state: str | None = None
    priority: str | None = None
    due_at: datetime | None = None
    active: bool | None = None


class ReleaseIn(BaseModel):
    name: str
    version: str
    description: str = ""
    state: str = "planned"
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    change_ids: list[str] = []
    active: bool = True


class ReleasePatch(BaseModel):
    name: str | None = None
    version: str | None = None
    description: str | None = None
    state: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    change_ids: list[str] | None = None
    active: bool | None = None


@router.get("/surveys")
async def list_surveys(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    return await list_records(repos.surveys, user, {"active": True}, page, page_size, "-created_at", None, scope_end_users=False)


@router.post("/surveys", status_code=201)
async def create_survey(payload: SurveyIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    if payload.scale_max <= payload.scale_min:
        raise HTTPException(400, "scale_max must be greater than scale_min")
    created = await repos.surveys.create(Survey(**payload.model_dump()).model_dump(mode="json"))
    await audit(repos, "survey", created["id"], user["id"], "create", None, created)
    return created


@router.patch("/surveys/{survey_id}")
async def patch_survey(survey_id: str, payload: SurveyPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.surveys, survey_id, "Survey")
    return await patch_record(repos.surveys, repos, survey_id, payload.model_dump(exclude_unset=True, mode="json"), "survey", user["id"])


@router.delete("/surveys/{survey_id}")
async def delete_survey(survey_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.surveys, survey_id, "Survey")
    return {"ok": await repos.surveys.update(survey_id, {"active": False}) is not None}


@router.get("/survey-responses")
async def list_survey_responses(survey_id: str | None = None, record_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    filters = {"survey_id": survey_id, "record_id": record_id}
    if not set(user.get("roles", [])).intersection({"agent", "manager", "admin"}):
        filters["requester_id"] = user["id"]
    return await repos.survey_responses.list(query_spec(filters=filters, page=page, page_size=page_size, sort="-created_at"))


@router.post("/survey-responses", status_code=201)
async def create_survey_response(payload: SurveyResponseIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    survey = await get_or_404(repos.surveys, payload.survey_id, "Survey")
    if payload.rating < survey.get("scale_min", 1) or payload.rating > survey.get("scale_max", 5):
        raise HTTPException(400, f"Rating must be between {survey.get('scale_min', 1)} and {survey.get('scale_max', 5)}")
    if not survey.get("active", True):
        raise HTTPException(400, "Survey is inactive")
    item = SurveyResponse(**payload.model_dump(), requester_id=user["id"])
    return await repos.survey_responses.create(item.model_dump(mode="json"))


@router.get("/improvements")
async def list_improvements(state: str | None = None, owner_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.improvements, user, {"state": state, "owner_id": owner_id, "active": True}, page, page_size, "-created_at", None, scope_end_users=False)


@router.post("/improvements", status_code=201)
async def create_improvement(payload: ImprovementIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    created = await repos.improvements.create(ImprovementInitiative(**payload.model_dump()).model_dump(mode="json"))
    await audit(repos, "improvement", created["id"], user["id"], "create", None, created)
    return created


@router.patch("/improvements/{item_id}")
async def patch_improvement(item_id: str, payload: ImprovementPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.improvements, item_id, "Improvement")
    return await patch_record(repos.improvements, repos, item_id, payload.model_dump(exclude_unset=True, mode="json"), "improvement", user["id"])


@router.delete("/improvements/{item_id}")
async def delete_improvement(item_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.improvements, item_id, "Improvement")
    return {"ok": await repos.improvements.update(item_id, {"active": False}) is not None}


@router.get("/releases")
async def list_releases(state: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.releases, user, {"state": state, "active": True}, page, page_size, "-created_at", None, scope_end_users=False)


@router.post("/releases", status_code=201)
async def create_release(payload: ReleaseIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    for change_id in payload.change_ids:
        await get_or_404(repos.changes, change_id, "Change")
    created = await repos.releases.create(Release(**payload.model_dump()).model_dump(mode="json"))
    await audit(repos, "release", created["id"], user["id"], "create", None, created)
    return created


@router.patch("/releases/{release_id}")
async def patch_release(release_id: str, payload: ReleasePatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.releases, release_id, "Release")
    return await patch_record(repos.releases, repos, release_id, payload.model_dump(exclude_unset=True, mode="json"), "release", user["id"])


@router.delete("/releases/{release_id}")
async def delete_release(release_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.releases, release_id, "Release")
    return {"ok": await repos.releases.update(release_id, {"active": False}) is not None}
