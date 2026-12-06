from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import Settings
from app.domain.models import JobExecution, ReportExecution
from app.domain.query import Filter, QuerySpec, query_spec
from app.services.integrations import deliver_integration
from app.services.workflow import emit_event, notify, parse_dt


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def due_spec(now: datetime) -> QuerySpec:
    return QuerySpec(
        filters=[
            Filter(field="active", op="eq", value=True),
            Filter(field="next_run_at", op="lte", value=now.isoformat()),
        ],
        sort=["next_run_at"],
        page_size=200,
    )


async def run_job(repos, job: dict, settings: Settings, actor_id: str = "system") -> dict:
    now = utcnow()
    execution = await repos.job_executions.create(JobExecution(job_id=job["id"]).model_dump(mode="json"))
    interval = max(int(job.get("interval_seconds") or 300), 5)
    await repos.scheduled_jobs.update(job["id"], {"last_run_at": now.isoformat(), "next_run_at": (now + timedelta(seconds=interval)).isoformat(), "run_count": int(job.get("run_count", 0)) + 1})
    try:
        result = await execute_job(repos, job, settings, actor_id)
        await repos.job_executions.update(execution["id"], {"status": "success", "finished_at": utcnow().isoformat(), "result": result})
        return await repos.scheduled_jobs.update(job["id"], {"last_status": "success"})
    except Exception as exc:
        error = str(exc)[:2000]
        await repos.job_executions.update(execution["id"], {"status": "failed", "finished_at": utcnow().isoformat(), "error": error})
        updated = await repos.scheduled_jobs.update(job["id"], {"last_status": "failed"})
        return {**(updated or job), "error": error}


async def execute_job(repos, job: dict, settings: Settings, actor_id: str) -> dict[str, Any]:
    job_type = job.get("job_type", "custom_event")
    config = job.get("config") or {}
    if job_type == "custom_event":
        event_type = config.get("event_type", "job.custom")
        event = await emit_event(repos, event_type, config.get("record_type", "scheduled_job"), job["id"], actor_id, {"job_id": job["id"], **(config.get("payload") or {})})
        return {"event_id": event.get("id"), "event_type": event_type}
    if job_type == "report_run":
        return await run_scheduled_report(repos, job, actor_id)
    if job_type == "report_subscription":
        return await run_report_subscription(repos, job, settings, actor_id)
    if job_type == "integration_retry":
        return await retry_due_deliveries(repos, settings)
    if job_type == "discovery_run":
        return await run_scheduled_discovery(repos, config)
    if job_type == "workflow_resume":
        from app.services.flows import resume_due_flow_runs
        return await resume_due_flow_runs(repos)
    if job_type == "import_run":
        from app.api.integration_hub import run_import_definition
        definition = await repos.import_definitions.get(config.get("definition_id", ""))
        if not definition or not definition.get("active", True):
            raise LookupError("Scheduled import definition was not found")
        return await run_import_definition(repos, definition)
    if job_type == "mailbox_poll":
        from app.api.integration_hub import poll_mailbox
        mailbox = await repos.mailbox_configs.get(config.get("mailbox_id", ""))
        if not mailbox or not mailbox.get("active", True):
            raise LookupError("Scheduled mailbox configuration was not found")
        return await poll_mailbox(repos, mailbox, {"id": actor_id, "roles": ["admin"]})
    if job_type == "sla_breach_check":
        return await escalate_sla_breaches(repos, actor_id)
    if job_type == "contract_renewal_check":
        return await notify_contract_renewals(repos, int(config.get("days", 60)), actor_id)
    raise ValueError(f"Unsupported job_type '{job_type}'")


async def escalate_sla_breaches(repos, actor_id: str = "system") -> dict:
    notified = 0
    for record_type, repo in {"incident": repos.incidents, "request": repos.requests, "change": repos.changes}.items():
        page = await repo.list(query_spec(filters={"active": True}, page_size=200))
        for record in page.items:
            changed = False
            instances = []
            for inst in record.get("sla_instances", []):
                inst = dict(inst)
                if inst.get("state") == "breached" and not inst.get("escalation_notified"):
                    definition = await repos.sla_definitions.get(inst.get("definition_id")) if inst.get("definition_id") else None
                    member_ids: list[str] = []
                    if definition and definition.get("escalation_group_id"):
                        group = await repos.groups.get(definition["escalation_group_id"])
                        member_ids = list((group or {}).get("member_ids") or [])
                    if not member_ids and record.get("assignee_id"):
                        member_ids = [record["assignee_id"]]
                    for uid in member_ids:
                        await notify(repos, uid, f"SLA breach on {record.get('number')}: {record.get('subject')}", record_type, record["id"])
                        notified += 1
                    inst["escalation_notified"] = True
                    changed = True
                instances.append(inst)
            if changed:
                await repo.update(record["id"], {"sla_instances": instances})
    return {"escalated_notifications": notified}


async def notify_contract_renewals(repos, days: int = 60, actor_id: str = "system") -> dict:
    now = utcnow()
    cutoff = now + timedelta(days=days)
    expiring = []
    for contract in (await repos.contracts.list(query_spec(filters={"active": True}, page_size=200))).items:
        ends = parse_dt(contract.get("ends_at"))
        if ends and now <= ends <= cutoff and not contract.get("renewal_notified"):
            expiring.append(contract)
    if not expiring:
        return {"expiring_contracts": 0}
    recipients = [u["id"] for u in (await repos.users.list(query_spec(filters={"active": True}, page_size=200))).items if "admin" in (u.get("roles") or [])]
    for contract in expiring:
        for uid in recipients:
            await notify(repos, uid, f"Contract '{contract.get('name')}' expires on {contract.get('ends_at')}", "contract", contract["id"])
        await repos.contracts.update(contract["id"], {"renewal_notified": True})
    return {"expiring_contracts": len(expiring), "contract_ids": [c["id"] for c in expiring]}


async def run_scheduled_report(repos, job: dict, actor_id: str) -> dict:
    from app.api.reports import run_report_definition

    config = job.get("config") or {}
    report = await repos.report_definitions.get(config.get("report_id", ""))
    if not report or not report.get("active", True):
        raise LookupError("Scheduled report was not found")
    result = await run_report_definition(repos, report, {"id": actor_id, "roles": ["admin"]})
    execution = await repos.report_executions.create(
        ReportExecution(
            report_id=report["id"],
            job_id=job["id"],
            actor_id=actor_id,
            total=result["total"],
            groups=result.get("groups", []),
            series=result.get("series", []),
        ).model_dump(mode="json")
    )
    await repos.report_definitions.update(report["id"], {"last_run_at": result["generated_at"]})
    await emit_event(repos, "report.generated", "report", report["id"], actor_id, {"job_id": job["id"], "execution_id": execution["id"], "total": result["total"]})
    return {"report_id": report["id"], "execution_id": execution["id"], "total": result["total"]}


async def run_report_subscription(repos, job: dict, settings: Settings, actor_id: str) -> dict:
    from app.api.reports import run_report_definition
    from app.domain.models import IntegrationDelivery
    from app.services.integrations import deliver_integration
    from app.services.workflow import notify

    config = job.get("config") or {}
    subscription = await repos.report_subscriptions.get(config.get("subscription_id", ""))
    if not subscription or not subscription.get("active", True):
        raise LookupError("Report subscription was not found")
    report = await repos.report_definitions.get(subscription["report_id"])
    if not report or not report.get("active", True):
        raise LookupError("Subscribed report was not found")
    result = await run_report_definition(repos, report, {"id": actor_id, "roles": ["admin"]})
    execution = await repos.report_executions.create(
        ReportExecution(report_id=report["id"], job_id=job["id"], actor_id=actor_id, total=result["total"], groups=result.get("groups", []), series=result.get("series", [])).model_dump(mode="json")
    )
    message = f"Report '{report['name']}' generated {result['total']} result(s)"
    for user_id in subscription.get("recipient_user_ids") or []:
        await notify(repos, user_id, message, "report", report["id"])
    delivered = None
    if subscription.get("integration_endpoint_id"):
        endpoint = await repos.integration_endpoints.get(subscription["integration_endpoint_id"])
        if endpoint and endpoint.get("active", True):
            delivery = await repos.integration_deliveries.create(
                IntegrationDelivery(
                    endpoint_id=endpoint["id"],
                    event_type="report.subscription",
                    record_type="report",
                    record_id=report["id"],
                    payload={"event_type": "report.subscription", "record_type": "report", "record_id": report["id"], "message": message, "total": result["total"], "execution_id": execution["id"]},
                ).model_dump(mode="json")
            )
            delivered = await deliver_integration(repos, delivery, endpoint, settings)
    await repos.report_subscriptions.update(subscription["id"], {"last_run_at": utcnow().isoformat(), "last_status": "success"})
    return {"subscription_id": subscription["id"], "execution_id": execution["id"], "delivery_id": delivered.get("id") if delivered else None, "total": result["total"]}


async def retry_due_deliveries(repos, settings: Settings) -> dict:
    now = utcnow().isoformat()
    spec = QuerySpec(
        filters=[
            Filter(field="status", op="in", value=["pending", "failed"]),
            Filter(field="next_attempt_at", op="lte", value=now),
        ],
        sort=["next_attempt_at"],
        page_size=100,
    )
    deliveries = await repos.integration_deliveries.list(spec)
    attempted = delivered = failed = 0
    for delivery in deliveries.items:
        endpoint = await repos.integration_endpoints.get(delivery["endpoint_id"])
        if not endpoint or not endpoint.get("active", True):
            continue
        attempted += 1
        result = await deliver_integration(repos, delivery, endpoint, settings)
        if result and result.get("status") == "delivered":
            delivered += 1
        else:
            failed += 1
    return {"attempted": attempted, "delivered": delivered, "failed": failed}


async def run_scheduled_discovery(repos, config: dict) -> dict:
    from app.api.itom import collect_resources, process_discovery_results
    from app.domain.models import DiscoveryRun

    source = await repos.discovery_sources.get(config.get("source_id", ""))
    if not source or not source.get("active", True):
        raise LookupError("Scheduled discovery source was not found")
    run = await repos.discovery_runs.create(DiscoveryRun(source_id=source["id"], mode=source.get("type", "api"), details={"scheduled": True}).model_dump(mode="json"))
    raw_resources = await collect_resources(source, repos)
    result = await process_discovery_results(repos, source, run, raw_resources)
    return {"run_id": result["id"], "status": result["status"], "discovered_count": result["discovered_count"]}


async def run_due_jobs(repos, settings: Settings) -> dict:
    jobs = await repos.scheduled_jobs.list(due_spec(utcnow()))
    results = [await run_job(repos, job, settings) for job in jobs.items]
    return {"count": len(results), "results": results}
