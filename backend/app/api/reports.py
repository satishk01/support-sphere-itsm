import csv
import io
from collections import defaultdict
from datetime import datetime, timezone
from statistics import mean
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.crud import get_or_404, patch_record
from app.api.deps import agent_roles, get_current_user, get_repos
from app.config import get_settings
from app.domain.models import Dashboard, DashboardWidget, ReportDefinition, ReportSubscription, ScheduledJob
from app.domain.query import query_spec
from app.services.jobs import run_report_subscription
from app.services.workflow import notify, parse_dt

router = APIRouter(tags=["reporting"])

OPEN_STATES = {
    "incident": {"new", "triage", "in_progress", "on_hold"},
    "request": {"submitted", "approval", "fulfillment"},
    "requested_item": {"submitted", "approval", "fulfillment"},
    "problem": {"new", "investigating", "known_error"},
    "change": {"draft", "submitted", "approved"},
    "task": {"open", "in_progress", "blocked"},
    "approval": {"requested"},
    "alert": {"open", "acknowledged"},
    "outage": {"active"},
}


def report_repo(repos, record_type: str):
    mapping = {
        "incident": repos.incidents,
        "request": repos.requests,
        "requested_item": repos.requested_items,
        "problem": repos.problems,
        "change": repos.changes,
        "task": repos.tasks,
        "approval": repos.approvals,
        "alert": repos.alerts,
        "outage": repos.outages,
        "asset": repos.assets,
        "service": repos.services,
        "service_offering": repos.service_offerings,
        "survey_response": repos.survey_responses,
        "improvement": repos.improvements,
        "release": repos.releases,
        "ci": repos.cis,
        "vendor": repos.vendors,
        "contract": repos.contracts,
    }
    return mapping.get(record_type)


def field_value(record: dict, field: str | None):
    if not field:
        return None
    value = record
    for part in field.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def bucket_date(value, bucket: str) -> str | None:
    parsed = parse_dt(value)
    if not parsed:
        return None
    if bucket == "week":
        iso = parsed.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if bucket == "month":
        return parsed.strftime("%Y-%m")
    return parsed.strftime("%Y-%m-%d")


def metric_value(records: list[dict], metric: str):
    if metric == "count":
        return len(records)
    if metric == "open_count":
        open_states = OPEN_STATES.get("incident", set())
        return len([record for record in records if record.get("state") in open_states])
    if metric == "breached_count":
        return len([record for record in records if any(sla.get("state") == "breached" for sla in record.get("sla_instances", []))])
    if metric == "avg_priority":
        values = [float(record["priority"]) for record in records if str(record.get("priority") or "").isdigit()]
        return round(mean(values), 2) if values else None
    if metric == "avg_elapsed_seconds":
        values = [float(sla.get("elapsed_seconds", 0)) for record in records for sla in record.get("sla_instances", [])]
        return round(mean(values), 2) if values else None
    if metric.startswith("avg_"):
        field = metric[4:]
        values = []
        for record in records:
            value = field_value(record, field)
            if isinstance(value, (int, float)):
                values.append(float(value))
        return round(mean(values), 2) if values else None
    return None


def summarize(records: list[dict], metrics: list[str], record_type: str) -> dict[str, Any]:
    result = {}
    for metric in metrics or ["count"]:
        if metric == "open_count":
            open_states = OPEN_STATES.get(record_type, set())
            result[metric] = len([record for record in records if record.get("state") in open_states])
        else:
            result[metric] = metric_value(records, metric)
    return result


def prepare_filters(definition: dict) -> dict:
    filters = dict(definition.get("filters") or {})
    created_from = filters.pop("created_from", None)
    created_to = filters.pop("created_to", None)
    open_only = filters.pop("open", False)
    sla_breached = filters.pop("sla_breached", False)
    filters["active"] = filters.get("active", True)
    if open_only:
        filters["state"] = sorted(OPEN_STATES.get(definition.get("record_type"), set()))
    return {"filters": filters, "created_from": created_from, "created_to": created_to, "sla_breached": sla_breached}


def report_columns(record: dict, requested: list[str]) -> list[str]:
    if requested:
        return requested
    preferred = [key for key in ["number", "subject", "name", "title", "state", "priority", "category", "assignee_id", "assignment_group_id", "created_at"] if key in record]
    return preferred or sorted(record.keys())[:10]


async def run_report_definition(repos, definition: dict, user: dict) -> dict:
    record_type = definition.get("record_type", "incident")
    repo = report_repo(repos, record_type)
    if not repo:
        raise HTTPException(400, f"Unsupported report record_type '{record_type}'")
    prepared = prepare_filters({**definition, "record_type": record_type})
    roles = set(user.get("roles", []))
    if not roles.intersection({"agent", "manager", "admin"}) and "requester_id" not in prepared["filters"]:
        prepared["filters"]["requester_id"] = user["id"]
    records = (await repo.list(query_spec(filters=prepared["filters"], page_size=200, sort="-created_at"))).items
    created_from = parse_dt(prepared["created_from"])
    created_to = parse_dt(prepared["created_to"])
    if created_from or created_to:
        records = [record for record in records if (not created_from or (parse_dt(record.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc)) >= created_from) and (not created_to or (parse_dt(record.get("created_at")) or datetime.max.replace(tzinfo=timezone.utc)) <= created_to)]
    if prepared.get("sla_breached"):
        records = [record for record in records if any(inst.get("state") == "breached" for inst in record.get("sla_instances", []))]

    metrics = definition.get("metrics") or ["count"]
    grouped = defaultdict(list)
    if definition.get("group_by"):
        for record in records:
            grouped[str(field_value(record, definition["group_by"]) or "Unspecified")].append(record)
    else:
        grouped["All"] = records

    series_by_bucket = defaultdict(list)
    if definition.get("date_field"):
        for record in records:
            bucket = bucket_date(field_value(record, definition["date_field"]), definition.get("date_bucket", "day"))
            if bucket:
                series_by_bucket[bucket].append(record)

    groups = [{"key": key, **summarize(items, metrics, record_type)} for key, items in sorted(grouped.items())]
    series = [{"bucket": key, **summarize(items, metrics, record_type)} for key, items in sorted(series_by_bucket.items())]
    columns = report_columns(records[0], definition.get("columns") or []) if records else (definition.get("columns") or [])
    rows = [{column: field_value(record, column) for column in columns} for record in records]
    return {
        "name": definition.get("name") or "Ad-hoc report",
        "record_type": record_type,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(records),
        "group_by": definition.get("group_by"),
        "metrics": metrics,
        "groups": groups,
        "series": series,
        "columns": columns,
        "rows": rows,
    }


class ReportIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    record_type: str = "incident"
    filters: dict = {}
    group_by: str | None = None
    date_field: str | None = None
    date_bucket: str = "day"
    metrics: list[str] = ["count"]
    columns: list[str] = []
    chart_type: str = "table"
    shared: bool = False
    schedule: str | None = None
    active: bool = True


class ReportPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    record_type: str | None = None
    filters: dict | None = None
    group_by: str | None = None
    date_field: str | None = None
    date_bucket: str | None = None
    metrics: list[str] | None = None
    columns: list[str] | None = None
    chart_type: str | None = None
    shared: bool | None = None
    schedule: str | None = None
    active: bool | None = None


class ReportRunIn(BaseModel):
    name: str = "Ad-hoc report"
    record_type: str
    filters: dict = {}
    group_by: str | None = None
    date_field: str | None = None
    date_bucket: str = "day"
    metrics: list[str] = ["count"]
    columns: list[str] = []
    chart_type: str = "table"


class DashboardIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    layout: list[dict] = []
    shared: bool = False
    active: bool = True


class DashboardPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    layout: list[dict] | None = None
    shared: bool | None = None
    active: bool | None = None


class DashboardWidgetIn(BaseModel):
    dashboard_id: str
    title: str = Field(min_length=1)
    type: str = "report"
    report_id: str | None = None
    config: dict = {}
    position: dict = {}
    active: bool = True


class DashboardWidgetPatch(BaseModel):
    title: str | None = None
    type: str | None = None
    report_id: str | None = None
    config: dict | None = None
    position: dict | None = None
    active: bool | None = None


class ReportSubscriptionIn(BaseModel):
    report_id: str
    recipient_user_ids: list[str] = []
    recipient_emails: list[str] = []
    integration_endpoint_id: str | None = None
    interval_seconds: int = Field(default=86400, ge=60)
    next_run_at: datetime | None = None
    active: bool = True


class ReportSubscriptionPatch(BaseModel):
    recipient_user_ids: list[str] | None = None
    recipient_emails: list[str] | None = None
    integration_endpoint_id: str | None = None
    interval_seconds: int | None = Field(default=None, ge=60)
    next_run_at: datetime | None = None
    active: bool | None = None


@router.get("/report-catalog")
async def report_catalog(user=Depends(agent_roles)):
    return {
        "record_types": ["incident", "request", "requested_item", "problem", "change", "task", "approval", "alert", "outage", "asset", "service", "service_offering", "survey_response", "improvement", "release", "ci", "vendor", "contract"],
        "metrics": ["count", "open_count", "breached_count", "avg_priority", "avg_elapsed_seconds", "avg_<field>"],
        "date_buckets": ["day", "week", "month"],
        "chart_types": ["table", "bar", "line", "pie"],
    }


@router.get("/reports")
async def list_reports(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    result = await repos.report_definitions.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="-updated_at"))
    roles = set(user.get("roles", []))
    if not roles.intersection({"manager", "admin"}):
        result.items = [item for item in result.items if item.get("owner_id") == user["id"] or item.get("shared")]
        result.total = len(result.items)
    return result


@router.post("/reports", status_code=201)
async def create_report(payload: ReportIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    if not report_repo(repos, payload.record_type):
        raise HTTPException(400, "Unsupported report record_type")
    item = ReportDefinition(**payload.model_dump(), owner_id=user["id"])
    if item.shared and not set(user.get("roles", [])).intersection({"manager", "admin"}):
        item.shared = False
    return await repos.report_definitions.create(item.model_dump(mode="json"))


@router.post("/reports/run")
async def run_ad_hoc_report(payload: ReportRunIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await run_report_definition(repos, payload.model_dump(mode="json"), user)


@router.get("/reports/{report_id}")
async def get_report(report_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    report = await get_or_404(repos.report_definitions, report_id, "Report")
    roles = set(user.get("roles", []))
    if report.get("owner_id") != user["id"] and not report.get("shared") and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "You cannot access this report")
    return report


@router.patch("/reports/{report_id}")
async def patch_report(report_id: str, payload: ReportPatch, repos=Depends(get_repos), user=Depends(get_current_user)):
    report = await get_or_404(repos.report_definitions, report_id, "Report")
    roles = set(user.get("roles", []))
    if report.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the owner can update this report")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    if patch.get("record_type") and not report_repo(repos, patch["record_type"]):
        raise HTTPException(400, "Unsupported report record_type")
    return await patch_record(repos.report_definitions, repos, report_id, patch, "report", user["id"])


@router.delete("/reports/{report_id}")
async def delete_report(report_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    report = await get_or_404(repos.report_definitions, report_id, "Report")
    roles = set(user.get("roles", []))
    if report.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the owner can delete this report")
    await patch_record(repos.report_definitions, repos, report_id, {"active": False}, "report", user["id"], "retire")
    return {"ok": True}


@router.post("/reports/{report_id}/run")
async def run_saved_report(report_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    report = await get_or_404(repos.report_definitions, report_id, "Report")
    result = await run_report_definition(repos, report, user)
    await repos.report_definitions.update(report_id, {"last_run_at": result["generated_at"]})
    return result


def csv_response(name: str, rows: list[dict], columns: list[str]) -> Response:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


@router.get("/reports/{report_id}/export")
async def export_report(report_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    report = await get_or_404(repos.report_definitions, report_id, "Report")
    result = await run_report_definition(repos, report, user)
    if result["groups"] and report.get("group_by"):
        columns = ["key", *result["metrics"]]
        return csv_response(report["name"], result["groups"], columns)
    return csv_response(report["name"], result["rows"], result["columns"])


def dashboard_access(dashboard: dict, user: dict) -> bool:
    roles = set(user.get("roles", []))
    return dashboard.get("owner_id") == user["id"] or dashboard.get("shared") or bool(roles.intersection({"manager", "admin"}))


@router.get("/dashboards")
async def list_dashboards(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    result = await repos.dashboards.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="name"))
    result.items = [item for item in result.items if dashboard_access(item, user)]
    result.total = len(result.items)
    return result


@router.post("/dashboards", status_code=201)
async def create_dashboard(payload: DashboardIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = Dashboard(**payload.model_dump(), owner_id=user["id"])
    if item.shared and not set(user.get("roles", [])).intersection({"manager", "admin"}):
        item.shared = False
    return await repos.dashboards.create(item.model_dump(mode="json"))


@router.get("/dashboards/{dashboard_id}")
async def get_dashboard(dashboard_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    dashboard = await get_or_404(repos.dashboards, dashboard_id, "Dashboard")
    if not dashboard_access(dashboard, user):
        raise HTTPException(403, "You cannot access this dashboard")
    widgets = await repos.dashboard_widgets.list(query_spec(filters={"dashboard_id": dashboard_id, "active": True}, page_size=100, sort="created_at"))
    rendered = []
    for widget in widgets.items:
        data = dict(widget)
        if widget.get("type") == "report" and widget.get("report_id"):
            report = await repos.report_definitions.get(widget["report_id"])
            data["result"] = await run_report_definition(repos, report, user) if report else None
        elif widget.get("type") == "metric":
            record_type = (widget.get("config") or {}).get("record_type", "incident")
            repo = report_repo(repos, record_type)
            if repo:
                records = await repo.list(query_spec(filters=(widget.get("config") or {}).get("filters") or {}, page_size=200))
                data["result"] = summarize(records.items, (widget.get("config") or {}).get("metrics") or ["count"], record_type)
        rendered.append(data)
    return {**dashboard, "widgets": rendered}


@router.patch("/dashboards/{dashboard_id}")
async def patch_dashboard(dashboard_id: str, payload: DashboardPatch, repos=Depends(get_repos), user=Depends(get_current_user)):
    dashboard = await get_or_404(repos.dashboards, dashboard_id, "Dashboard")
    roles = set(user.get("roles", []))
    if dashboard.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the owner can update this dashboard")
    return await patch_record(repos.dashboards, repos, dashboard_id, payload.model_dump(exclude_unset=True, mode="json"), "dashboard", user["id"])


@router.delete("/dashboards/{dashboard_id}")
async def delete_dashboard(dashboard_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    dashboard = await get_or_404(repos.dashboards, dashboard_id, "Dashboard")
    roles = set(user.get("roles", []))
    if dashboard.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the owner can delete this dashboard")
    return await patch_record(repos.dashboards, repos, dashboard_id, {"active": False}, "dashboard", user["id"], "retire")


@router.post("/dashboard-widgets", status_code=201)
async def create_dashboard_widget(payload: DashboardWidgetIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    dashboard = await get_or_404(repos.dashboards, payload.dashboard_id, "Dashboard")
    roles = set(user.get("roles", []))
    if dashboard.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the dashboard owner can add widgets")
    if payload.type not in {"report", "metric", "text"}:
        raise HTTPException(400, "Unsupported widget type")
    if payload.report_id:
        await get_or_404(repos.report_definitions, payload.report_id, "Report")
    return await repos.dashboard_widgets.create(DashboardWidget(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/dashboard-widgets/{widget_id}")
async def patch_dashboard_widget(widget_id: str, payload: DashboardWidgetPatch, repos=Depends(get_repos), user=Depends(get_current_user)):
    widget = await get_or_404(repos.dashboard_widgets, widget_id, "Dashboard widget")
    dashboard = await get_or_404(repos.dashboards, widget["dashboard_id"], "Dashboard")
    roles = set(user.get("roles", []))
    if dashboard.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the dashboard owner can update widgets")
    return await patch_record(repos.dashboard_widgets, repos, widget_id, payload.model_dump(exclude_unset=True, mode="json"), "dashboard_widget", user["id"])


@router.delete("/dashboard-widgets/{widget_id}")
async def delete_dashboard_widget(widget_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    widget = await get_or_404(repos.dashboard_widgets, widget_id, "Dashboard widget")
    dashboard = await get_or_404(repos.dashboards, widget["dashboard_id"], "Dashboard")
    roles = set(user.get("roles", []))
    if dashboard.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the dashboard owner can delete widgets")
    return await patch_record(repos.dashboard_widgets, repos, widget_id, {"active": False}, "dashboard_widget", user["id"], "retire")


@router.get("/report-subscriptions")
async def list_report_subscriptions(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.report_subscriptions.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="next_run_at"))


@router.post("/report-subscriptions", status_code=201)
async def create_report_subscription(payload: ReportSubscriptionIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    report = await get_or_404(repos.report_definitions, payload.report_id, "Report")
    roles = set(user.get("roles", []))
    if report.get("owner_id") != user["id"] and not report.get("shared") and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "You cannot subscribe to this report")
    if payload.integration_endpoint_id:
        await get_or_404(repos.integration_endpoints, payload.integration_endpoint_id, "Integration endpoint")
    data = payload.model_dump(mode="json")
    data["owner_id"] = user["id"]
    if not data.get("next_run_at"):
        data["next_run_at"] = datetime.now(timezone.utc).isoformat()
    subscription = await repos.report_subscriptions.create(ReportSubscription(**data).model_dump(mode="json"))
    job = ScheduledJob(name=f"Deliver report {report['name']}", job_type="report_subscription", interval_seconds=payload.interval_seconds, next_run_at=subscription["next_run_at"], config={"subscription_id": subscription["id"]})
    created_job = await repos.scheduled_jobs.create(job.model_dump(mode="json"))
    return await repos.report_subscriptions.update(subscription["id"], {"last_status": "scheduled", "next_run_at": created_job["next_run_at"], "job_id": created_job["id"]})


@router.patch("/report-subscriptions/{subscription_id}")
async def patch_report_subscription(subscription_id: str, payload: ReportSubscriptionPatch, repos=Depends(get_repos), user=Depends(get_current_user)):
    subscription = await get_or_404(repos.report_subscriptions, subscription_id, "Report subscription")
    roles = set(user.get("roles", []))
    if subscription.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the subscription owner can update it")
    return await patch_record(repos.report_subscriptions, repos, subscription_id, payload.model_dump(exclude_unset=True, mode="json"), "report_subscription", user["id"])


@router.delete("/report-subscriptions/{subscription_id}")
async def delete_report_subscription(subscription_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    subscription = await get_or_404(repos.report_subscriptions, subscription_id, "Report subscription")
    roles = set(user.get("roles", []))
    if subscription.get("owner_id") != user["id"] and not roles.intersection({"manager", "admin"}):
        raise HTTPException(403, "Only the subscription owner can delete it")
    return await patch_record(repos.report_subscriptions, repos, subscription_id, {"active": False}, "report_subscription", user["id"], "retire")


@router.post("/report-subscriptions/{subscription_id}/run")
async def run_subscription_now(subscription_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    subscription = await get_or_404(repos.report_subscriptions, subscription_id, "Report subscription")
    job = {"id": None, "job_type": "report_subscription", "config": {"subscription_id": subscription_id}}
    return await run_report_subscription(repos, job, get_settings(), user["id"])


def result_title(record: dict, record_type: str) -> str:
    number = record.get("number")
    title = record.get("subject") or record.get("name") or record.get("title") or record.get("email") or record.get("id")
    return f"{number} {title}" if number else str(title)


@router.get("/search")
async def unified_search(q: str, types: str | None = None, limit: int = 8, repos=Depends(get_repos), user=Depends(get_current_user)):
    if len(q.strip()) < 2:
        raise HTTPException(400, "Search query must contain at least two characters")
    selected = {item.strip() for item in (types or "").split(",") if item.strip()}
    roles = set(user.get("roles", []))
    internal = roles.intersection({"agent", "manager", "admin"})
    mapping = {
        "incident": (repos.incidents, "/incidents"),
        "request": (repos.requests, "/requests"),
        "requested_item": (repos.requested_items, "/requested-items"),
        "problem": (repos.problems, "/problems"),
        "change": (repos.changes, "/changes"),
        "ci": (repos.cis, "/cmdb"),
        "service": (repos.services, "/services"),
        "kb_article": (repos.kb_articles, "/knowledge"),
        "asset": (repos.assets, "/assets"),
        "task": (repos.tasks, "/tasks"),
        "alert": (repos.alerts, "/alerts"),
        "release": (repos.releases, "/releases"),
        "improvement": (repos.improvements, "/improvements"),
    }
    if internal:
        mapping["user"] = (repos.users, "/users")
        mapping["group"] = (repos.groups, "/groups")
    results = []
    facets = {}
    for record_type, (repo, route) in mapping.items():
        if selected and record_type not in selected:
            continue
        filters = {"active": True}
        if not internal and record_type in {"incident", "request", "requested_item", "task", "approval"}:
            filters["requester_id"] = user["id"]
        page = await repo.list(query_spec(filters=filters, q=q, page_size=min(limit, 20)))
        facets[record_type] = page.total
        for item in page.items:
            results.append({"record_type": record_type, "id": item["id"], "title": result_title(item, record_type), "state": item.get("state") or item.get("status"), "route": f"{route}/{item['id']}", "record": item})
    return {"query": q, "total": len(results), "facets": facets, "results": results}
