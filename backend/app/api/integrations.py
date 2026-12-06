from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.crud import get_or_404, patch_record
from app.api.deps import admin_roles, agent_roles, get_current_user, get_repos
from app.config import get_settings
from app.domain.models import InboundEmail, Incident, IntegrationDelivery, IntegrationEndpoint
from app.domain.query import query_spec
from app.services.integrations import deliver_integration, dispatch_integrations, render_template
from app.services.workflow import add_activity, apply_assignment_rules, audit, create_sla_instances, emit_event, next_number, workflow_record_repo

router = APIRouter(tags=["integrations"])


def public_endpoint(endpoint: dict) -> dict:
    item = dict(endpoint)
    url = item.get("url")
    if url:
        item["url"] = url if len(url) <= 18 else f"{url[:12]}…{url[-6:]}"
        item["url_masked"] = True
    return item


def public_page(page):
    page.items = [public_endpoint(item) for item in page.items]
    return page


class IntegrationEndpointIn(BaseModel):
    name: str = Field(min_length=1)
    channel: str = "webhook"
    url: str | None = None
    event_types: list[str] = []
    template: str = "{{event_type}} on {{record_type}} {{record_id}}"
    to_addresses: list[str] = []
    active: bool = True


class IntegrationEndpointPatch(BaseModel):
    name: str | None = None
    channel: str | None = None
    url: str | None = None
    event_types: list[str] | None = None
    template: str | None = None
    to_addresses: list[str] | None = None
    active: bool | None = None


@router.get("/integration-endpoints")
async def list_integration_endpoints(channel: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    result = await repos.integration_endpoints.list(query_spec(filters={"channel": channel, "active": True}, page=page, page_size=page_size, sort="created_at"))
    return public_page(result)


@router.post("/integration-endpoints", status_code=201)
async def create_integration_endpoint(payload: IntegrationEndpointIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    if payload.channel not in {"webhook", "slack", "teams", "smtp"}:
        raise HTTPException(400, "Unsupported integration channel")
    if payload.channel != "smtp" and not payload.url:
        raise HTTPException(400, "Endpoint URL is required")
    item = IntegrationEndpoint(**payload.model_dump())
    created = await repos.integration_endpoints.create(item.model_dump(mode="json"))
    return public_endpoint(created)


@router.get("/integration-endpoints/{endpoint_id}")
async def get_integration_endpoint(endpoint_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return public_endpoint(await get_or_404(repos.integration_endpoints, endpoint_id, "Integration endpoint"))


@router.patch("/integration-endpoints/{endpoint_id}")
async def patch_integration_endpoint(endpoint_id: str, payload: IntegrationEndpointPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.integration_endpoints, endpoint_id, "Integration endpoint")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    if isinstance(patch.get("url"), str) and "…" in patch["url"]:
        patch.pop("url")
    updated = await patch_record(repos.integration_endpoints, repos, endpoint_id, patch, "integration_endpoint", user["id"])
    return public_endpoint(updated)


@router.delete("/integration-endpoints/{endpoint_id}")
async def delete_integration_endpoint(endpoint_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.integration_endpoints, endpoint_id, "Integration endpoint")
    return await patch_record(repos.integration_endpoints, repos, endpoint_id, {"active": False}, "integration_endpoint", user["id"], "retire")


@router.post("/integration-endpoints/{endpoint_id}/test")
async def test_integration_endpoint(endpoint_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    endpoint = await get_or_404(repos.integration_endpoints, endpoint_id, "Integration endpoint")
    event = {
        "id": None,
        "event_type": "integration.test",
        "record_type": "integration_endpoint",
        "record_id": endpoint_id,
        "actor_id": user["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "payload": {"message": "Integration endpoint test"},
    }
    delivery = IntegrationDelivery(endpoint_id=endpoint_id, event_type=event["event_type"], record_type=event["record_type"], record_id=endpoint_id, payload=event)
    created = await repos.integration_deliveries.create(delivery.model_dump(mode="json"))
    return await deliver_integration(repos, created, endpoint, get_settings())


@router.get("/integration-deliveries")
async def list_integration_deliveries(endpoint_id: str | None = None, status: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.integration_deliveries.list(query_spec(filters={"endpoint_id": endpoint_id, "status": status, "active": True}, page=page, page_size=page_size, sort="-created_at"))


@router.post("/integration-deliveries/{delivery_id}/retry")
async def retry_integration_delivery(delivery_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    delivery = await get_or_404(repos.integration_deliveries, delivery_id, "Integration delivery")
    endpoint = await get_or_404(repos.integration_endpoints, delivery["endpoint_id"], "Integration endpoint")
    return await deliver_integration(repos, delivery, endpoint, get_settings())


class InboundEmailIn(BaseModel):
    mailbox: str = "support"
    sender: str
    subject: str
    body: str = ""
    record_type: str | None = None
    record_id: str | None = None
    parsed_fields: dict[str, Any] = {}


@router.get("/inbound-emails")
async def list_inbound_emails(status: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.inbound_emails.list(query_spec(filters={"status": status, "active": True}, page=page, page_size=page_size, sort="-created_at"))


@router.post("/inbound-emails", status_code=201)
async def ingest_inbound_email(payload: InboundEmailIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    email = InboundEmail(**payload.model_dump())
    created = await repos.inbound_emails.create(email.model_dump(mode="json"))
    try:
        result = await process_inbound_email(repos, created, user)
        updated = await repos.inbound_emails.update(created["id"], {"status": "processed", "record_type": result.get("record_type"), "record_id": result.get("record_id")})
        return {**updated, "result": result}
    except Exception as exc:
        await repos.inbound_emails.update(created["id"], {"status": "failed", "error": str(exc)[:1000]})
        raise


async def process_inbound_email(repos, email: dict, user: dict) -> dict:
    record_type = email.get("record_type")
    record_id = email.get("record_id")
    if record_type and record_id:
        repo = workflow_record_repo(repos, record_type)
        if not repo or not await repo.get(record_id):
            raise HTTPException(404, "Referenced record not found")
        await add_activity(repos, record_type, record_id, user["id"], f"Email from {email['sender']}: {email['subject']}\n\n{email.get('body', '')}", "email", "internal", "email")
        return {"record_type": record_type, "record_id": record_id, "action": "activity"}

    fields = email.get("parsed_fields") or {}
    incident = Incident(
        subject=email["subject"],
        description=email.get("body", ""),
        number=await next_number(repos.incidents, "INC"),
        requester_id=user["id"],
        contact_channel="email",
        impact=fields.get("impact", "medium"),
        urgency=fields.get("urgency", "medium"),
        category=fields.get("category"),
        ci_id=fields.get("ci_id"),
        service_id=fields.get("service_id"),
        assignment_group_id=fields.get("assignment_group_id"),
        assignee_id=fields.get("assignee_id"),
    )
    data = incident.model_dump(mode="json")
    await apply_assignment_rules(repos, "incident", data)
    data["sla_instances"] = await create_sla_instances(repos, "incident", data["priority"], data)
    created = await repos.incidents.create(data)
    await audit(repos, "incident", created["id"], user["id"], "create", None, created)
    await emit_event(repos, "email.incident_created", "incident", created["id"], user["id"], {"email_id": email["id"], "sender": email["sender"]})
    return {"record_type": "incident", "record_id": created["id"], "action": "incident_created", "number": created.get("number")}


class InboundEmailPatch(BaseModel):
    status: str | None = None
    active: bool | None = None


@router.patch("/inbound-emails/{email_id}")
async def patch_inbound_email(email_id: str, payload: InboundEmailPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.inbound_emails, email_id, "Inbound email")
    return await patch_record(repos.inbound_emails, repos, email_id, payload.model_dump(exclude_unset=True, mode="json"), "inbound_email", user["id"])


@router.delete("/inbound-emails/{email_id}")
async def delete_inbound_email(email_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.inbound_emails, email_id, "Inbound email")
    return await patch_record(repos.inbound_emails, repos, email_id, {"active": False}, "inbound_email", user["id"], "retire")
