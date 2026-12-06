import asyncio
import email
import imaplib
from datetime import datetime, timezone
from email.header import decode_header
from typing import Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.crud import get_or_404, patch_record
from app.api.deps import admin_roles, agent_roles, get_repos
from app.config import get_settings
from app.domain.models import ConnectorDefinition, ImportDefinition, ImportRun, InboundEmail, IntegrationSecret, MailboxConfig
from app.domain.query import query_spec
from app.services.secrets import decrypt_secret, encrypt_secret
from app.services.workflow import audit, workflow_record_repo

router = APIRouter(tags=["integration-hub"])


class SecretIn(BaseModel):
    name: str = Field(min_length=1)
    secret_type: str = "generic"
    value: str = Field(min_length=1)
    metadata: dict = {}
    active: bool = True


class SecretPatch(BaseModel):
    name: str | None = None
    secret_type: str | None = None
    value: str | None = None
    metadata: dict | None = None
    active: bool | None = None


class ConnectorIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    base_url: str | None = None
    auth_secret_id: str | None = None
    actions: list[dict] = []
    active: bool = True


class ConnectorPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    description: str | None = None
    base_url: str | None = None
    auth_secret_id: str | None = None
    actions: list[dict] | None = None
    active: bool | None = None


class ImportDefinitionIn(BaseModel):
    name: str = Field(min_length=1)
    source_type: str = "api"
    endpoint: str | None = None
    target_record_type: str = "incident"
    transform_map: dict = {}
    match_field: str | None = None
    defaults: dict = {}
    rows: list[dict] = []
    active: bool = True


class MailboxIn(BaseModel):
    name: str = Field(min_length=1)
    mailbox: str = "support"
    host: str
    port: int = 993
    username: str
    password_secret_id: str | None = None
    use_tls: bool = True
    folder: str = "INBOX"
    default_fields: dict = {}
    active: bool = True


class ConnectorInvokeIn(BaseModel):
    action: str
    payload: dict = {}


def public_secret(item: dict) -> dict:
    result = dict(item)
    result.pop("value_ciphertext", None)
    result["value_masked"] = True
    return result


@router.get("/integration-secrets")
async def list_secrets(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(admin_roles)):
    result = await repos.integration_secrets.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="name"))
    result.items = [public_secret(item) for item in result.items]
    return result


@router.post("/integration-secrets", status_code=201)
async def create_secret(payload: SecretIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    item = IntegrationSecret(**payload.model_dump(exclude={"value"}), value_ciphertext=encrypt_secret(payload.value, get_settings()))
    created = await repos.integration_secrets.create(item.model_dump(mode="json"))
    await audit(repos, "integration_secret", created["id"], user["id"], "create", None, public_secret(created))
    return public_secret(created)


@router.patch("/integration-secrets/{secret_id}")
async def patch_secret(secret_id: str, payload: SecretPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.integration_secrets, secret_id, "Integration secret")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    if patch.pop("value", None):
        patch["value_ciphertext"] = encrypt_secret(payload.value, get_settings())
        patch["last_rotated_at"] = datetime.now(timezone.utc).isoformat()
    updated = await patch_record(repos.integration_secrets, repos, secret_id, patch, "integration_secret", user["id"])
    return public_secret(updated)


@router.delete("/integration-secrets/{secret_id}")
async def delete_secret(secret_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.integration_secrets, secret_id, "Integration secret")
    return await patch_record(repos.integration_secrets, repos, secret_id, {"active": False}, "integration_secret", user["id"], "retire")


@router.get("/connectors")
async def list_connectors(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.connector_definitions.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="name"))


@router.post("/connectors", status_code=201)
async def create_connector(payload: ConnectorIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    if payload.auth_secret_id:
        await get_or_404(repos.integration_secrets, payload.auth_secret_id, "Integration secret")
    return await repos.connector_definitions.create(ConnectorDefinition(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/connectors/{connector_id}")
async def patch_connector(connector_id: str, payload: ConnectorPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.connector_definitions, connector_id, "Connector")
    return await patch_record(repos.connector_definitions, repos, connector_id, payload.model_dump(exclude_unset=True, mode="json"), "connector", user["id"])


async def connector_headers(repos, connector: dict) -> dict:
    headers = {}
    if not connector.get("auth_secret_id"):
        return headers
    secret = await repos.integration_secrets.get(connector["auth_secret_id"])
    if not secret or not secret.get("active", True):
        return headers
    token = decrypt_secret(secret["value_ciphertext"], get_settings())
    if secret.get("secret_type") in {"bearer_token", "oauth_client"}:
        headers["Authorization"] = f"Bearer {token}"
    elif secret.get("secret_type") == "api_key":
        headers["X-API-Key"] = token
    return headers


@router.post("/connectors/{connector_id}/invoke")
async def invoke_connector(connector_id: str, payload: ConnectorInvokeIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    connector = await get_or_404(repos.connector_definitions, connector_id, "Connector")
    action = next((item for item in connector.get("actions") or [] if item.get("name") == payload.action), None)
    if not action:
        raise HTTPException(404, "Connector action not found")
    if not connector.get("base_url"):
        raise HTTPException(400, "Connector base_url is not configured")
    method = action.get("method", "post").lower()
    path = action.get("path", "")
    url = connector["base_url"].rstrip("/") + "/" + path.lstrip("/")
    headers = {**(action.get("headers") or {}), **await connector_headers(repos, connector)}
    async with httpx.AsyncClient(timeout=get_settings().webhook_timeout_seconds) as client:
        response = await client.request(method, url, json=payload.payload, headers=headers)
    return {"status_code": response.status_code, "body": response.json() if response.headers.get("content-type", "").startswith("application/json") else response.text}


@router.get("/import-definitions")
async def list_import_definitions(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.import_definitions.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="name"))


@router.post("/import-definitions", status_code=201)
async def create_import_definition(payload: ImportDefinitionIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    if payload.source_type not in {"api", "inline"}:
        raise HTTPException(400, "Unsupported source_type")
    if payload.source_type == "api" and not payload.endpoint:
        raise HTTPException(400, "API imports require an endpoint")
    if not workflow_record_repo(repos, payload.target_record_type) and payload.target_record_type not in {"ci", "asset", "service", "vendor", "contract", "kb_article", "user", "group"}:
        raise HTTPException(400, "Unsupported target_record_type")
    return await repos.import_definitions.create(ImportDefinition(**payload.model_dump()).model_dump(mode="json"))


def import_repo(repos, record_type: str):
    repo = workflow_record_repo(repos, record_type)
    if repo:
        return repo
    return {
        "ci": repos.cis,
        "asset": repos.assets,
        "service": repos.services,
        "vendor": repos.vendors,
        "contract": repos.contracts,
        "kb_article": repos.kb_articles,
        "user": repos.users,
        "group": repos.groups,
    }.get(record_type)


def transform_row(definition: dict, row: dict) -> dict:
    mapping = definition.get("transform_map") or {}
    target = dict(definition.get("defaults") or {})
    if not mapping:
        target.update(row)
    for target_field, spec in mapping.items():
        if isinstance(spec, str):
            target[target_field] = row.get(spec)
        elif isinstance(spec, dict):
            value = row.get(spec.get("source", ""), spec.get("default"))
            target[target_field] = spec.get("value", value)
    return {key: value for key, value in target.items() if value is not None}


async def import_rows(definition: dict) -> list[dict]:
    if definition.get("source_type") == "inline":
        return definition.get("rows") or []
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(definition["endpoint"])
        response.raise_for_status()
        data = response.json()
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ["items", "rows", "results", "data"]:
            if isinstance(data.get(key), list):
                return data[key]
    raise ValueError("Import endpoint did not return a JSON array")


async def run_import_definition(repos, definition: dict) -> dict:
    run = await repos.import_runs.create(ImportRun(definition_id=definition["id"]).model_dump(mode="json"))
    repo = import_repo(repos, definition["target_record_type"])
    created_ids = []
    updated_count = 0
    errors = []
    try:
        rows = await import_rows(definition)
        for index, row in enumerate(rows):
            try:
                item = transform_row(definition, row)
                item.setdefault("active", True)
                match_field = definition.get("match_field")
                existing = None
                if match_field and item.get(match_field):
                    found = await repo.list(query_spec(filters={match_field: item[match_field]}, page_size=1))
                    existing = found.items[0] if found.items else None
                if existing:
                    await repo.update(existing["id"], item)
                    created_ids.append(existing["id"])
                    updated_count += 1
                else:
                    now = datetime.now(timezone.utc).isoformat()
                    item.update({"id": item.get("id") or str(uuid4()), "created_at": item.get("created_at") or now, "updated_at": item.get("updated_at") or now})
                    created = await repo.create(item)
                    created_ids.append(created["id"])
            except Exception as exc:
                errors.append(f"row {index + 1}: {exc}"[:1000])
        status = "completed" if not errors else "failed"
        return await repos.import_runs.update(run["id"], {"status": status, "total": len(rows), "created_count": len(created_ids) - updated_count, "updated_count": updated_count, "errors": errors, "created_record_ids": created_ids, "finished_at": datetime.now(timezone.utc).isoformat()})
    except Exception as exc:
        return await repos.import_runs.update(run["id"], {"status": "failed", "errors": [str(exc)[:1000]], "finished_at": datetime.now(timezone.utc).isoformat()})


@router.post("/import-definitions/{definition_id}/run", status_code=202)
async def run_import(definition_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    definition = await get_or_404(repos.import_definitions, definition_id, "Import definition")
    return await run_import_definition(repos, definition)


@router.get("/import-runs")
async def list_import_runs(definition_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.import_runs.list(query_spec(filters={"definition_id": definition_id}, page=page, page_size=page_size, sort="-created_at"))


@router.get("/mailbox-configs")
async def list_mailboxes(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await repos.mailbox_configs.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="name"))


@router.post("/mailbox-configs", status_code=201)
async def create_mailbox(payload: MailboxIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    if payload.password_secret_id:
        await get_or_404(repos.integration_secrets, payload.password_secret_id, "Integration secret")
    return await repos.mailbox_configs.create(MailboxConfig(**payload.model_dump()).model_dump(mode="json"))


def decoded_header(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    return "".join(part.decode(encoding or "utf-8", errors="replace") if isinstance(part, bytes) else part for part, encoding in parts)


def poll_mailbox_sync(config: dict, password: str) -> list[dict]:
    cls = imaplib.IMAP4_SSL if config.get("use_tls", True) else imaplib.IMAP4
    mailbox = cls(config["host"], int(config.get("port", 993)))
    messages = []
    try:
        mailbox.login(config["username"], password)
        mailbox.select(config.get("folder", "INBOX"))
        _, data = mailbox.search(None, "UNSEEN")
        for message_id in data[0].split():
            _, fetched = mailbox.fetch(message_id, "(RFC822)")
            message = email.message_from_bytes(fetched[0][1])
            body = ""
            if message.is_multipart():
                for part in message.walk():
                    if part.get_content_type() == "text/plain":
                        body += part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="replace")
            else:
                body = message.get_payload(decode=True).decode(message.get_content_charset() or "utf-8", errors="replace")
            messages.append({"sender": decoded_header(message.get("From")), "subject": decoded_header(message.get("Subject")) or "(no subject)", "body": body})
            mailbox.store(message_id, "+FLAGS", "\\Seen")
    finally:
        try:
            mailbox.logout()
        except Exception:
            pass
    return messages


async def poll_mailbox(repos, config: dict, actor: dict) -> dict:
    from app.api.integrations import process_inbound_email

    secret = await get_or_404(repos.integration_secrets, config.get("password_secret_id"), "Integration secret")
    password = decrypt_secret(secret["value_ciphertext"], get_settings())
    messages = await asyncio.to_thread(poll_mailbox_sync, config, password)
    results = []
    for message in messages:
        item = InboundEmail(mailbox=config.get("mailbox", "support"), sender=message["sender"], subject=message["subject"], body=message["body"], parsed_fields=config.get("default_fields") or {})
        created = await repos.inbound_emails.create(item.model_dump(mode="json"))
        result = await process_inbound_email(repos, created, actor)
        results.append(await repos.inbound_emails.update(created["id"], {"status": "processed", "record_type": result["record_type"], "record_id": result["record_id"]}))
    return {"polled": len(messages), "processed": len(results), "emails": results}


@router.post("/mailbox-configs/{mailbox_id}/poll")
async def poll_mailbox_now(mailbox_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    config = await get_or_404(repos.mailbox_configs, mailbox_id, "Mailbox configuration")
    return await poll_mailbox(repos, config, user)
