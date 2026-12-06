import asyncio
import fnmatch
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

import httpx

from app.config import Settings
from app.domain.models import IntegrationDelivery
from app.domain.query import query_spec


def event_matches(endpoint: dict, event: dict) -> bool:
    patterns = endpoint.get("event_types") or ["*"]
    return any(fnmatch.fnmatch(event.get("event_type", ""), pattern) for pattern in patterns)


def render_template(template: str, context: dict[str, Any]) -> str:
    rendered = template or ""
    for key, value in context.items():
        rendered = rendered.replace("{{" + key + "}}", str(value if value is not None else ""))
    return rendered


async def dispatch_integrations(repos, event: dict, settings: Settings) -> int:
    endpoints = await repos.integration_endpoints.list(query_spec(filters={"active": True}, page_size=200))
    delivered = 0
    for endpoint in endpoints.items:
        if not event_matches(endpoint, event):
            continue
        payload = {
            "event_type": event.get("event_type"),
            "record_type": event.get("record_type"),
            "record_id": event.get("record_id"),
            "actor_id": event.get("actor_id"),
            "occurred_at": event.get("created_at"),
            "payload": event.get("payload") or {},
        }
        delivery = IntegrationDelivery(
            endpoint_id=endpoint["id"],
            event_id=event.get("id"),
            event_type=event.get("event_type", "unknown"),
            record_type=event.get("record_type"),
            record_id=event.get("record_id"),
            payload=payload,
        )
        created = await repos.integration_deliveries.create(delivery.model_dump(mode="json"))
        await deliver_integration(repos, created, endpoint, settings)
        delivered += 1
    return delivered


async def deliver_integration(repos, delivery: dict, endpoint: dict, settings: Settings) -> dict:
    attempts = int(delivery.get("attempts", 0)) + 1
    patch: dict[str, Any] = {"attempts": attempts}
    try:
        channel = endpoint.get("channel", "webhook")
        if channel == "smtp":
            if not settings.smtp_host:
                patch.update(status="skipped", error="SMTP_HOST is not configured")
            elif not endpoint.get("to_addresses"):
                patch.update(status="skipped", error="Endpoint has no email recipients")
            else:
                await asyncio.to_thread(send_smtp, endpoint, delivery, settings)
                patch.update(status="delivered", delivered_at=datetime.now(timezone.utc).isoformat(), error=None)
        else:
            if not endpoint.get("url"):
                patch.update(status="skipped", error="Endpoint URL is not configured")
            else:
                body = webhook_body(endpoint, delivery)
                async with httpx.AsyncClient(timeout=settings.webhook_timeout_seconds) as client:
                    response = await client.post(endpoint["url"], json=body)
                patch.update(
                    status="delivered" if response.is_success else "failed",
                    response_status=response.status_code,
                    response_body=response.text[:2000],
                    delivered_at=datetime.now(timezone.utc).isoformat() if response.is_success else None,
                    error=None if response.is_success else f"HTTP {response.status_code}",
                )
    except Exception as exc:
        patch.update(status="failed", error=str(exc)[:1000])

    if patch.get("status") == "failed":
        max_attempts = int(delivery.get("max_attempts") or 3)
        if attempts >= max_attempts:
            patch.update(status="dead_letter", dead_lettered_at=datetime.now(timezone.utc).isoformat(), next_attempt_at=None)
        else:
            retry_seconds = min(60 * attempts, 900)
            patch["next_attempt_at"] = (datetime.now(timezone.utc) + timedelta(seconds=retry_seconds)).isoformat()
    elif patch.get("status") == "delivered":
        patch.update(next_attempt_at=None, dead_lettered_at=None)
    return await repos.integration_deliveries.update(delivery["id"], patch)


def webhook_body(endpoint: dict, delivery: dict) -> dict:
    text = render_template(endpoint.get("template") or "{{event_type}} on {{record_type}} {{record_id}}", delivery.get("payload") or {})
    channel = endpoint.get("channel")
    if channel in {"slack", "teams"}:
        return {"text": text}
    return delivery.get("payload") or {"text": text}


def send_smtp(endpoint: dict, delivery: dict, settings: Settings):
    context = delivery.get("payload") or {}
    subject = render_template("[SupportSphere] {{event_type}} {{record_type}} {{record_id}}", context)
    body = render_template(endpoint.get("template") or "{{event_type}} on {{record_type}} {{record_id}}", context)
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = ", ".join(endpoint.get("to_addresses") or [])
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        if settings.smtp_use_tls:
            smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password or "")
        smtp.send_message(message)
