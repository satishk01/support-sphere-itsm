from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.crud import get_or_404, patch_record
from app.api.deps import admin_roles, agent_roles, get_repos
from app.config import get_settings
from app.domain.models import ScheduledJob
from app.domain.query import query_spec
from app.services.jobs import run_due_jobs, run_job
from app.services.workflow import audit

router = APIRouter(tags=["platform-jobs"])


class ScheduledJobIn(BaseModel):
    name: str = Field(min_length=1)
    job_type: str = "custom_event"
    interval_seconds: int = Field(default=300, ge=5)
    config: dict = {}
    next_run_at: datetime | None = None
    active: bool = True


class ScheduledJobPatch(BaseModel):
    name: str | None = None
    job_type: str | None = None
    interval_seconds: int | None = Field(default=None, ge=5)
    config: dict | None = None
    next_run_at: datetime | None = None
    active: bool | None = None


def validate_job(payload: ScheduledJobIn | ScheduledJobPatch):
    job_type = payload.job_type
    if job_type and job_type not in {"custom_event", "report_run", "report_subscription", "integration_retry", "discovery_run", "workflow_resume", "import_run", "mailbox_poll"}:
        raise HTTPException(400, "Unsupported job_type")


@router.get("/scheduled-jobs")
async def list_scheduled_jobs(job_type: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.scheduled_jobs.list(query_spec(filters={"job_type": job_type, "active": True}, page=page, page_size=page_size, sort="next_run_at"))


@router.post("/scheduled-jobs", status_code=201)
async def create_scheduled_job(payload: ScheduledJobIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    validate_job(payload)
    data = payload.model_dump(mode="json")
    if not data.get("next_run_at"):
        data["next_run_at"] = datetime.now(timezone.utc).isoformat()
    created = await repos.scheduled_jobs.create(ScheduledJob(**data).model_dump(mode="json"))
    await audit(repos, "scheduled_job", created["id"], user["id"], "create", None, created)
    return created


@router.get("/scheduled-jobs/{job_id}")
async def get_scheduled_job(job_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.scheduled_jobs, job_id, "Scheduled job")


@router.patch("/scheduled-jobs/{job_id}")
async def patch_scheduled_job(job_id: str, payload: ScheduledJobPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    validate_job(payload)
    await get_or_404(repos.scheduled_jobs, job_id, "Scheduled job")
    return await patch_record(repos.scheduled_jobs, repos, job_id, payload.model_dump(exclude_unset=True, mode="json"), "scheduled_job", user["id"])


@router.delete("/scheduled-jobs/{job_id}")
async def delete_scheduled_job(job_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.scheduled_jobs, job_id, "Scheduled job")
    return await patch_record(repos.scheduled_jobs, repos, job_id, {"active": False}, "scheduled_job", user["id"], "retire")


@router.post("/scheduled-jobs/{job_id}/run")
async def run_scheduled_job_now(job_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    job = await get_or_404(repos.scheduled_jobs, job_id, "Scheduled job")
    return await run_job(repos, job, get_settings(), user["id"])


@router.post("/scheduled-jobs/run-due")
async def run_due_jobs_now(repos=Depends(get_repos), user=Depends(admin_roles)):
    return await run_due_jobs(repos, get_settings())


@router.get("/job-executions")
async def list_job_executions(job_id: str | None = None, status: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.job_executions.list(query_spec(filters={"job_id": job_id, "status": status}, page=page, page_size=page_size, sort="-created_at"))


@router.get("/report-executions")
async def list_report_executions(report_id: str | None = None, job_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.report_executions.list(query_spec(filters={"report_id": report_id, "job_id": job_id}, page=page, page_size=page_size, sort="-created_at"))
