import asyncio
import json
import socket
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import admin_roles, agent_roles, get_repos
from app.config import get_settings
from app.domain.models import Alert, AlertRule, CI, DiscoveredResource, DiscoveryRun, DiscoverySource, Incident, MonitoringConnector, ProcessSnapshot, ReconciliationRule, ServiceMap
from app.domain.query import query_spec
from app.services.secrets import decrypt_secret
from app.services.workflow import apply_assignment_rules, audit, conditions_match, create_sla_instances, next_number, render_workflow_text

router = APIRouter(tags=["operations-extensibility"])


class DiscoverySourceIn(BaseModel):
    name: str
    type: str = "api"
    endpoint: str | None = None
    schedule: str | None = None
    config: dict[str, Any] = {}
    credentials_ref: str | None = None
    active: bool = True


class DiscoverySourcePatch(BaseModel):
    name: str | None = None
    type: str | None = None
    endpoint: str | None = None
    schedule: str | None = None
    config: dict[str, Any] | None = None
    credentials_ref: str | None = None
    active: bool | None = None


class DiscoveryImportIn(BaseModel):
    resources: list[dict[str, Any]] = Field(min_length=1)


class AlertIn(BaseModel):
    source: str
    severity: str = "info"
    title: str
    message: str = ""
    ci_id: str | None = None
    service_id: str | None = None
    dedupe_key: str | None = None
    auto_create_incident: bool = False


class ReconciliationRuleIn(BaseModel):
    name: str
    resource_type: str | None = None
    ci_class: str | None = None
    match_fields: list[str] = []
    priority: int = 100
    active: bool = True


class AlertRuleIn(BaseModel):
    name: str
    conditions: dict = {}
    action: str = "group"
    group_key_template: str | None = None
    auto_create_incident: bool = False
    priority: int = 100
    active: bool = True


class MonitoringConnectorIn(BaseModel):
    name: str
    connector_type: str = "generic"
    endpoint: str | None = None
    auth_secret_id: str | None = None
    field_map: dict = {}
    active: bool = True


class ServiceMapIn(BaseModel):
    name: str
    root_ci_id: str
    depth: int = 2


class ProcessSnapshotIn(BaseModel):
    process_name: str
    record_type: str = "incident"
    metrics: dict = {}


@router.get("/discovery-sources")
async def list_discovery_sources(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await list_records(repos.discovery_sources, user, {"active": True}, page, page_size, "-created_at", None, scope_end_users=False)


@router.post("/discovery-sources", status_code=201)
async def create_discovery_source(payload: DiscoverySourceIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    created = await repos.discovery_sources.create(DiscoverySource(**payload.model_dump()).model_dump(mode="json"))
    await audit(repos, "discovery_source", created["id"], user["id"], "create", None, created)
    return created


@router.patch("/discovery-sources/{source_id}")
async def patch_discovery_source(source_id: str, payload: DiscoverySourcePatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.discovery_sources, source_id, "Discovery source")
    return await patch_record(repos.discovery_sources, repos, source_id, payload.model_dump(exclude_unset=True, mode="json"), "discovery_source", user["id"])


@router.delete("/discovery-sources/{source_id}")
async def delete_discovery_source(source_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.discovery_sources, source_id, "Discovery source")
    return {"ok": await repos.discovery_sources.update(source_id, {"active": False}) is not None}


def normalize_resource(source_id: str, item: dict[str, Any]) -> dict:
    external_id = str(item.get("external_id") or item.get("id") or item.get("name") or item.get("hostname") or item.get("address") or item.get("host") or "resource")
    attributes = dict(item.get("attributes") or {})
    for key, value in item.items():
        if key not in {"external_id", "id", "name", "hostname", "resource_type", "type", "status", "ci_id", "attributes"}:
            attributes[key] = value
    return {
        "source_id": source_id,
        "external_id": external_id,
        "name": str(item.get("name") or item.get("hostname") or external_id),
        "resource_type": str(item.get("resource_type") or item.get("type") or "unknown"),
        "status": str(item.get("status") or "discovered"),
        "attributes": attributes,
        "ci_id": item.get("ci_id"),
    }


async def probe_target(target: dict) -> dict:
    protocol = str(target.get("protocol") or "tcp").lower()
    host = target.get("host") or target.get("address")
    if not host:
        return {"status": "down", "error": "Target host is required"}
    started = time.monotonic()
    status = "down"
    error = None
    detail: dict[str, Any] = {}
    try:
        if protocol in {"http", "https"}:
            port = target.get("port") or (443 if protocol == "https" else 80)
            path = str(target.get("path") or "/")
            url = f"{protocol}://{host}:{port}{path if path.startswith('/') else '/' + path}"
            async with httpx.AsyncClient(timeout=float(target.get("timeout", 5)), verify=False, follow_redirects=True) as client:
                response = await client.get(url)
            status = "up" if response.status_code < 500 else "down"
            detail = {"url": url, "status_code": response.status_code}
        elif protocol == "tcp":
            port = int(target.get("port") or 0)
            if not port:
                raise ValueError("TCP targets require port")
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=float(target.get("timeout", 3)))
            writer.close()
            await writer.wait_closed()
            status = "up"
            detail = {"port": port}
        elif protocol == "ping":
            address = await asyncio.to_thread(socket.gethostbyname, host)
            status = "up"
            detail = {"resolved_address": address, "note": "DNS resolution check; ICMP requires elevated network permissions"}
        else:
            error = f"Unsupported agentless protocol '{protocol}'"
    except Exception as exc:
        error = str(exc)[:500]
    return {
        "external_id": target.get("external_id") or f"{protocol}:{host}:{target.get('port', '')}",
        "name": target.get("name") or host,
        "resource_type": target.get("resource_type") or "endpoint",
        "status": status,
        "attributes": {**detail, "protocol": protocol, "host": host, "port": target.get("port"), "latency_ms": int((time.monotonic() - started) * 1000), "error": error},
    }


def simulated_resources(source: dict) -> list[dict]:
    config = source.get("config") or {}
    count = int(config.get("count", 3))
    prefix = config.get("prefix") or source.get("name", "resource").lower().replace(" ", "-")
    resource_type = config.get("resource_type", "server")
    return [
        {
            "external_id": f"{prefix}-{index}",
            "name": f"{prefix}-{index}",
            "resource_type": resource_type,
            "status": "discovered",
            "attributes": {"environment": config.get("environment", "demo"), "source": "simulation"},
        }
        for index in range(1, count + 1)
    ]


def collect_aws_sync(config: dict, credentials: dict | None = None) -> list[dict]:
    import boto3

    credentials = credentials or {}
    resources = []
    for region in config.get("regions") or [config.get("region", "us-east-1")]:
        ec2 = boto3.client(
            "ec2",
            region_name=region,
            aws_access_key_id=credentials.get("access_key_id"),
            aws_secret_access_key=credentials.get("secret_access_key"),
            aws_session_token=credentials.get("session_token"),
        )
        for reservation in ec2.describe_instances().get("Reservations", []):
            for instance in reservation.get("Instances", []):
                tags = {tag.get("Key"): tag.get("Value") for tag in instance.get("Tags", [])}
                resources.append({
                    "external_id": instance.get("InstanceId"),
                    "name": tags.get("Name") or instance.get("InstanceId"),
                    "resource_type": "aws_ec2_instance",
                    "status": "discovered" if instance.get("State", {}).get("Name") == "running" else "inactive",
                    "attributes": {"provider": "aws", "region": region, "instance_type": instance.get("InstanceType"), "private_ip": instance.get("PrivateIpAddress"), "public_ip": instance.get("PublicIpAddress"), "state": instance.get("State", {}).get("Name"), "tags": tags},
                })
    return resources


async def cloud_credentials(repos, source: dict) -> dict | None:
    if not repos or not source.get("credentials_ref"):
        return None
    secret = await repos.integration_secrets.get(source["credentials_ref"])
    if not secret:
        return None
    value = decrypt_secret(secret["value_ciphertext"], get_settings())
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return {"access_token": value}


async def collect_cloud_resources(repos, source: dict) -> list[dict]:
    config = source.get("config") or {}
    provider = str(config.get("provider") or "generic").lower()
    credentials = await cloud_credentials(repos, source)
    if provider == "aws":
        return await asyncio.to_thread(collect_aws_sync, config, credentials)
    if provider == "azure":
        try:
            from azure.identity import DefaultAzureCredential
            from azure.mgmt.compute import ComputeManagementClient
        except ImportError as exc:
            raise HTTPException(400, "Azure discovery requires azure-identity and azure-mgmt-compute packages") from exc
        subscription_id = config.get("subscription_id") or (credentials or {}).get("subscription_id")
        if not subscription_id:
            raise HTTPException(400, "Azure discovery requires config.subscription_id")
        credential = DefaultAzureCredential()
        client = ComputeManagementClient(credential, subscription_id)
        vms = await asyncio.to_thread(lambda: list(client.virtual_machines.list_all()))
        return [{"external_id": vm.id, "name": vm.name, "resource_type": "azure_vm", "status": "discovered", "attributes": {"provider": "azure", "location": vm.location, "vm_size": getattr(vm.hardware_profile, "vm_size", None)}} for vm in vms]
    if provider in {"gcp", "google"}:
        try:
            from google.cloud import compute_v1
        except ImportError as exc:
            raise HTTPException(400, "GCP discovery requires google-cloud-compute") from exc
        project = config.get("project") or (credentials or {}).get("project")
        if not project:
            raise HTTPException(400, "GCP discovery requires config.project")
        client = compute_v1.InstancesClient()
        instances = await asyncio.to_thread(lambda: list(client.aggregated_list(project=project)))
        resources = []
        for zone, scoped in instances:
            for vm in scoped.instances:
                resources.append({"external_id": str(vm.id), "name": vm.name, "resource_type": "gcp_instance", "status": "discovered" if vm.status == "RUNNING" else "inactive", "attributes": {"provider": "gcp", "zone": zone, "machine_type": vm.machine_type, "status": vm.status}})
        return resources
    raise HTTPException(400, "Cloud discovery supports providers aws, azure, gcp, or generic imported inventory")


async def collect_resources(source: dict, repos=None) -> list[dict]:
    source_type = source.get("type", "api")
    config = source.get("config") or {}
    if source_type == "simulation":
        return simulated_resources(source)
    if config.get("resources"):
        return config["resources"]
    if source_type == "agentless":
        return await asyncio.gather(*(probe_target(target) for target in config.get("targets", [])))
    if source_type == "cloud":
        if config.get("simulate"):
            return simulated_resources({**source, "name": f"{config.get('provider', 'cloud')}-{source.get('name', 'resources')}"})
        return await collect_cloud_resources(repos, source)
    endpoint = source.get("endpoint")
    if source_type == "api" and endpoint and endpoint.startswith(("http://", "https://")):
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(endpoint, headers=config.get("headers") or {})
            response.raise_for_status()
            payload = response.json()
        if isinstance(payload, list):
            return payload
        return payload.get("resources") or payload.get("items") or payload.get("data") or []
    if source_type in {"api", "import"}:
        return []
    raise HTTPException(400, f"Unsupported discovery source type '{source_type}'")


def resource_field_value(resource: dict, field: str):
    if field in resource and resource[field] is not None:
        return resource[field]
    return (resource.get("attributes") or {}).get(field)


def ci_field_value(ci: dict, field: str):
    if field in ci and ci[field] is not None:
        return ci[field]
    return (ci.get("attributes") or {}).get(field)


async def find_ci_by_reconciliation_rules(repos, resource: dict, config: dict):
    rules = (await repos.reconciliation_rules.list(query_spec(filters={"active": True}, page_size=200, sort="priority"))).items
    ci_class = resource.get("resource_type") or config.get("ci_class")
    candidates = None
    for rule in rules:
        if rule.get("resource_type") and rule["resource_type"] != resource.get("resource_type"):
            continue
        if rule.get("ci_class") and rule["ci_class"] != ci_class:
            continue
        if candidates is None:
            candidates = (await repos.cis.list(query_spec(filters={"active": True}, page_size=200))).items
        for field in rule.get("match_fields") or []:
            value = resource_field_value(resource, field)
            if value in (None, ""):
                continue
            for ci in candidates:
                if ci_field_value(ci, field) == value:
                    return ci
    return None


async def upsert_ci_for_resource(repos, resource: dict, source: dict, run_created: list[str], run_updated: list[str]):
    config = source.get("config") or {}
    if not config.get("promote_to_ci"):
        return resource.get("ci_id")
    existing = None
    if resource.get("ci_id"):
        existing = await repos.cis.get(resource["ci_id"])
    if not existing:
        existing = await find_ci_by_reconciliation_rules(repos, resource, config)
    if not existing:
        matches = await repos.cis.list(query_spec(filters={"name": resource["name"], "active": True}, page_size=1))
        existing = matches.items[0] if matches.items else None
    ci_patch = {
        "name": resource["name"],
        "ci_class": resource.get("resource_type") or config.get("ci_class") or "server",
        "attributes": {**(existing or {}).get("attributes", {}), **resource.get("attributes", {}), "discovery_source_id": source["id"], "external_id": resource["external_id"]},
        "status": "active" if resource.get("status") != "down" else "inactive",
    }
    if existing:
        updated = await repos.cis.update(existing["id"], ci_patch)
        run_updated.append(existing["id"])
        return updated["id"]
    created = await repos.cis.create(CI(**ci_patch).model_dump(mode="json"))
    run_created.append(created["id"])
    return created["id"]


async def process_discovery_results(repos, source: dict, run: dict, raw_resources: list[dict]) -> dict:
    created_ci_ids: list[str] = []
    updated_ci_ids: list[str] = []
    errors: list[str] = []
    now = datetime.now(timezone.utc).isoformat()
    for raw in raw_resources:
        try:
            resource = normalize_resource(source["id"], raw)
            matches = await repos.discovered_resources.list(query_spec(filters={"source_id": source["id"], "external_id": resource["external_id"], "active": True}, page_size=1))
            existing = matches.items[0] if matches.items else None
            ci_id = await upsert_ci_for_resource(repos, resource, source, created_ci_ids, updated_ci_ids)
            patch = {**resource, "ci_id": ci_id, "last_seen_at": now}
            if existing:
                await repos.discovered_resources.update(existing["id"], patch)
            else:
                await repos.discovered_resources.create(DiscoveredResource(**patch).model_dump(mode="json"))
        except Exception as exc:
            errors.append(str(exc)[:500])
    status = "completed" if not errors or raw_resources else "failed"
    updated = await repos.discovery_runs.update(run["id"], {
        "status": status,
        "finished_at": now,
        "discovered_count": len(raw_resources),
        "created_ci_ids": created_ci_ids,
        "updated_ci_ids": updated_ci_ids,
        "errors": errors,
    })
    await repos.discovery_sources.update(source["id"], {"last_run_at": now, "last_status": status})
    return updated


@router.post("/discovery-sources/{source_id}/run", status_code=202)
async def run_discovery_source(source_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    source = await get_or_404(repos.discovery_sources, source_id, "Discovery source")
    run = DiscoveryRun(source_id=source_id, mode=source.get("type", "api"), details={"requested_by": user["id"]})
    created_run = await repos.discovery_runs.create(run.model_dump(mode="json"))
    try:
        raw_resources = await collect_resources(source, repos)
        result = await process_discovery_results(repos, source, created_run, raw_resources)
    except Exception as exc:
        result = await repos.discovery_runs.update(created_run["id"], {"status": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "errors": [str(exc)[:1000]]})
        await repos.discovery_sources.update(source_id, {"last_run_at": datetime.now(timezone.utc).isoformat(), "last_status": "failed"})
    await audit(repos, "discovery_source", source_id, user["id"], "run", None, result)
    return result


@router.post("/discovery-sources/{source_id}/import", status_code=201)
async def import_discovery_resources(source_id: str, payload: DiscoveryImportIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    source = await get_or_404(repos.discovery_sources, source_id, "Discovery source")
    run = await repos.discovery_runs.create(DiscoveryRun(source_id=source_id, mode="import").model_dump(mode="json"))
    return await process_discovery_results(repos, source, run, payload.resources)


@router.get("/discovery-runs")
async def list_discovery_runs(source_id: str | None = None, status: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.discovery_runs.list(query_spec(filters={"source_id": source_id, "status": status}, page=page, page_size=page_size, sort="-created_at"))


@router.get("/discovered-resources")
async def list_discovered_resources(source_id: str | None = None, status: str | None = None, resource_type: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.discovered_resources.list(query_spec(filters={"source_id": source_id, "status": status, "resource_type": resource_type, "active": True}, page=page, page_size=page_size, sort="-last_seen_at"))


@router.post("/discovered-resources/{resource_id}/promote")
async def promote_discovered_resource(resource_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    resource = await get_or_404(repos.discovered_resources, resource_id, "Discovered resource")
    created: list[str] = []
    updated: list[str] = []
    source = await get_or_404(repos.discovery_sources, resource["source_id"], "Discovery source")
    ci_id = await upsert_ci_for_resource(repos, resource, {**source, "config": {**(source.get("config") or {}), "promote_to_ci": True}}, created, updated)
    return await repos.discovered_resources.update(resource_id, {"ci_id": ci_id, "status": "promoted"})


@router.get("/reconciliation-rules")
async def list_reconciliation_rules(repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.reconciliation_rules.list(query_spec(filters={"active": True}, page_size=200, sort="priority"))


@router.post("/reconciliation-rules", status_code=201)
async def create_reconciliation_rule(payload: ReconciliationRuleIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await repos.reconciliation_rules.create(ReconciliationRule(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/reconciliation-rules/{rule_id}")
async def update_reconciliation_rule(rule_id: str, payload: dict, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.reconciliation_rules, rule_id, "Reconciliation rule")
    return await repos.reconciliation_rules.update(rule_id, payload)


@router.delete("/reconciliation-rules/{rule_id}")
async def delete_reconciliation_rule(rule_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.reconciliation_rules, rule_id, "Reconciliation rule")
    return await repos.reconciliation_rules.update(rule_id, {"active": False})


async def build_service_map(repos, root_ci_id: str, depth: int) -> tuple[list[dict], list[dict]]:
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    frontier = [(root_ci_id, 0)]
    seen: set[str] = set()
    while frontier:
        ci_id, level = frontier.pop(0)
        if ci_id in seen or level > depth:
            continue
        seen.add(ci_id)
        ci = await repos.cis.get(ci_id)
        if not ci:
            continue
        nodes[ci_id] = {"id": ci_id, "name": ci.get("name"), "ci_class": ci.get("ci_class"), "status": ci.get("status"), "depth": level}
        for rel in ci.get("relationships", []):
            target = rel.get("target_ci_id")
            if not target:
                continue
            edges.append({"source_ci_id": ci_id, "target_ci_id": target, "type": rel.get("type", "related_to")})
            if target not in seen:
                frontier.append((target, level + 1))
        inbound = await repos.cis.list(query_spec(filters={"active": True}, page_size=200))
        for other in inbound.items:
            for rel in other.get("relationships", []):
                if rel.get("target_ci_id") == ci_id and not any(e["source_ci_id"] == other["id"] and e["target_ci_id"] == ci_id for e in edges):
                    edges.append({"source_ci_id": other["id"], "target_ci_id": ci_id, "type": rel.get("type", "related_to")})
                    if other["id"] not in seen:
                        frontier.append((other["id"], level + 1))
    return list(nodes.values()), edges


@router.get("/service-maps")
async def list_service_maps(repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.service_maps.list(query_spec(filters={"active": True}, page_size=200, sort="-created_at"))


@router.post("/service-maps", status_code=201)
async def create_service_map(payload: ServiceMapIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.cis, payload.root_ci_id, "CI")
    nodes, edges = await build_service_map(repos, payload.root_ci_id, payload.depth)
    item = ServiceMap(name=payload.name, root_ci_id=payload.root_ci_id, nodes=nodes, edges=edges)
    return await repos.service_maps.create(item.model_dump(mode="json"))


@router.get("/service-maps/{map_id}")
async def get_service_map(map_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.service_maps, map_id, "Service map")


@router.post("/service-maps/{map_id}/refresh")
async def refresh_service_map(map_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    existing = await get_or_404(repos.service_maps, map_id, "Service map")
    max_depth = max((n.get("depth", 0) for n in existing.get("nodes", [])), default=2)
    nodes, edges = await build_service_map(repos, existing["root_ci_id"], max_depth or 2)
    return await repos.service_maps.update(map_id, {"nodes": nodes, "edges": edges, "generated_at": datetime.now(timezone.utc).isoformat()})


@router.get("/alert-rules")
async def list_alert_rules(repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.alert_rules.list(query_spec(filters={"active": True}, page_size=200, sort="priority"))


@router.post("/alert-rules", status_code=201)
async def create_alert_rule(payload: AlertRuleIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await repos.alert_rules.create(AlertRule(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/alert-rules/{rule_id}")
async def update_alert_rule(rule_id: str, payload: dict, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.alert_rules, rule_id, "Alert rule")
    return await repos.alert_rules.update(rule_id, payload)


@router.delete("/alert-rules/{rule_id}")
async def delete_alert_rule(rule_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.alert_rules, rule_id, "Alert rule")
    return await repos.alert_rules.update(rule_id, {"active": False})


@router.get("/monitoring-connectors")
async def list_monitoring_connectors(repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.monitoring_connectors.list(query_spec(filters={"active": True}, page_size=200))


@router.post("/monitoring-connectors", status_code=201)
async def create_monitoring_connector(payload: MonitoringConnectorIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await repos.monitoring_connectors.create(MonitoringConnector(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/monitoring-connectors/{connector_id}")
async def update_monitoring_connector(connector_id: str, payload: dict, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.monitoring_connectors, connector_id, "Monitoring connector")
    return await repos.monitoring_connectors.update(connector_id, payload)


@router.delete("/monitoring-connectors/{connector_id}")
async def delete_monitoring_connector(connector_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.monitoring_connectors, connector_id, "Monitoring connector")
    return await repos.monitoring_connectors.update(connector_id, {"active": False})


def map_connector_alert(payload: dict, field_map: dict) -> dict:
    defaults = {"source": "monitoring", "severity": "info", "title": "Alert", "message": ""}
    data = dict(defaults)
    for target_field, source_field in (field_map or {}).items():
        if source_field in payload:
            data[target_field] = payload[source_field]
    for key in ("source", "severity", "title", "message", "ci_id", "service_id", "dedupe_key"):
        if key not in field_map and key in payload:
            data[key] = payload[key]
    return data


@router.post("/monitoring-connectors/{connector_id}/poll")
async def poll_monitoring_connector(connector_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    connector = await get_or_404(repos.monitoring_connectors, connector_id, "Monitoring connector")
    if not connector.get("endpoint"):
        raise HTTPException(400, "Connector has no endpoint configured")
    headers = {}
    if connector.get("auth_secret_id"):
        secret = await repos.integration_secrets.get(connector["auth_secret_id"])
        if secret:
            headers["Authorization"] = f"Bearer {decrypt_secret(secret['value_ciphertext'], get_settings())}"
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            response = await client.get(connector["endpoint"], headers=headers)
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"Connector poll failed: {exc}")
        except ValueError:
            raise HTTPException(502, "Connector returned invalid JSON")
    raw_alerts = payload if isinstance(payload, list) else payload.get("alerts") or payload.get("data") or []
    ingested = []
    for raw in raw_alerts:
        alert_data = map_connector_alert(raw, connector.get("field_map") or {})
        alert_data.setdefault("source", connector.get("name") or "monitoring")
        ingested.append(await ingest_alert(repos, alert_data, user["id"]))
    return {"connector_id": connector_id, "ingested": len(ingested), "alerts": ingested}


@router.get("/alerts")
async def list_alerts(state: str | None = None, severity: str | None = None, ci_id: str | None = None, dedupe_key: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.alerts.list(query_spec(filters={"state": state, "severity": severity, "ci_id": ci_id, "dedupe_key": dedupe_key, "active": True}, page=page, page_size=page_size, sort="-created_at"))


async def alert_suppressed_by_maintenance(repos, data: dict) -> str | None:
    ci_id = data.get("ci_id")
    if not ci_id:
        return None
    now = datetime.now(timezone.utc).isoformat()
    windows = (await repos.maintenance_windows.list(query_spec(filters={"active": True}, page_size=200))).items
    service_id = data.get("service_id")
    for window in windows:
        if window.get("ci_id") and window["ci_id"] != ci_id:
            continue
        if window.get("service_id") and window["service_id"] != service_id:
            continue
        start = window.get("starts_at") or ""
        end = window.get("ends_at") or ""
        if start <= now <= end:
            return f"CI in maintenance window '{window.get('name', window['id'])}'"
    return None


async def matching_alert_rule(repos, data: dict):
    rules = (await repos.alert_rules.list(query_spec(filters={"active": True}, page_size=200, sort="priority"))).items
    for rule in rules:
        if conditions_match(data, rule.get("conditions")):
            return rule
    return None


async def create_alert_incident(repos, alert: dict, actor_id: str) -> dict:
    incident = Incident(
        subject=alert["title"],
        description=alert.get("message") or f"Alert from {alert['source']}",
        impact="high" if alert.get("severity") in {"critical", "high"} else "medium",
        urgency="high" if alert.get("severity") in {"critical", "high"} else "medium",
        category="Operations",
        ci_id=alert.get("ci_id"),
        service_id=alert.get("service_id"),
        contact_channel="monitoring",
        number=await next_number(repos.incidents, "INC"),
        requester_id=actor_id,
    )
    incident_data = incident.model_dump(mode="json")
    await apply_assignment_rules(repos, "incident", incident_data)
    incident_data["sla_instances"] = await create_sla_instances(repos, "incident", incident_data["priority"], incident_data)
    created_incident = await repos.incidents.create(incident_data)
    await audit(repos, "incident", created_incident["id"], actor_id, "create", None, created_incident)
    return created_incident


async def ingest_alert(repos, data: dict, actor_id: str, auto_create_incident: bool = False) -> dict:
    if data.get("dedupe_key"):
        existing = await repos.alerts.list(query_spec(filters={"dedupe_key": data["dedupe_key"], "state": ["open", "acknowledged"], "active": True}, page_size=1, sort="-created_at"))
        if existing.items:
            item = existing.items[0]
            updated = await repos.alerts.update(item["id"], {
                "occurrence_count": int(item.get("occurrence_count", 1)) + 1,
                "last_seen_at": datetime.now(timezone.utc).isoformat(),
                "message": data.get("message") or item.get("message", ""),
                "severity": data.get("severity") or item.get("severity"),
            })
            await audit(repos, "alert", item["id"], actor_id, "deduplicated", item, updated)
            return updated
    rule = await matching_alert_rule(repos, data)
    if rule:
        data["correlation_rule_id"] = rule["id"]
        if rule.get("action") == "suppress":
            data["suppressed"] = True
            data["suppression_reason"] = f"Suppressed by rule '{rule['name']}'"
            data["state"] = "suppressed"
        elif rule.get("action") == "group" and rule.get("group_key_template"):
            group_key = render_workflow_text(rule["group_key_template"], data)
            data["group_key"] = group_key
            parents = await repos.alerts.list(query_spec(filters={"group_key": group_key, "parent_alert_id": None, "state": ["open", "acknowledged"], "active": True}, page_size=1, sort="-created_at"))
            if parents.items:
                parent = parents.items[0]
                data["parent_alert_id"] = parent["id"]
                data["state"] = "grouped"
                data["suppressed"] = True
                data["suppression_reason"] = f"Grouped under alert {parent['id']}"
                await repos.alerts.update(parent["id"], {"occurrence_count": int(parent.get("occurrence_count", 1)) + 1, "last_seen_at": datetime.now(timezone.utc).isoformat()})
        elif rule.get("action") == "create_incident":
            auto_create_incident = True
        if rule.get("auto_create_incident"):
            auto_create_incident = True
    if not data.get("suppressed"):
        reason = await alert_suppressed_by_maintenance(repos, data)
        if reason:
            data["suppressed"] = True
            data["suppression_reason"] = reason
            data["state"] = "suppressed"
    data["last_seen_at"] = datetime.now(timezone.utc).isoformat()
    created = await repos.alerts.create(Alert(**data).model_dump(mode="json"))
    await audit(repos, "alert", created["id"], actor_id, "create", None, created)
    if auto_create_incident and not created.get("suppressed"):
        incident = await create_alert_incident(repos, created, actor_id)
        created = await repos.alerts.update(created["id"], {"incident_id": incident["id"]})
    return created


@router.post("/alerts", status_code=201)
async def create_alert(payload: AlertIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    data = payload.model_dump(exclude={"auto_create_incident"}, mode="json")
    return await ingest_alert(repos, data, user["id"], payload.auto_create_incident)


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(alert_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.alerts, alert_id, "Alert")
    updated = await repos.alerts.update(alert_id, {"state": "acknowledged"})
    await audit(repos, "alert", alert_id, user["id"], "acknowledge", before, updated)
    return updated


@router.post("/alerts/{alert_id}/close")
async def close_alert(alert_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.alerts, alert_id, "Alert")
    updated = await repos.alerts.update(alert_id, {"state": "closed", "active": False})
    await audit(repos, "alert", alert_id, user["id"], "close", before, updated)
    return updated


@router.get("/process-snapshots")
async def list_process_snapshots(process_name: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.process_snapshots.list(query_spec(filters={"process_name": process_name, "active": True}, page=page, page_size=page_size, sort="-created_at"))


@router.post("/process-snapshots", status_code=201)
async def create_process_snapshot(payload: ProcessSnapshotIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.process_snapshots.create(ProcessSnapshot(**payload.model_dump()).model_dump(mode="json"))


@router.post("/process-snapshots/capture", status_code=201)
async def capture_process_snapshot(process_name: str = "incident_flow", repos=Depends(get_repos), user=Depends(agent_roles)):
    incidents = (await repos.incidents.list(query_spec(filters={"active": True}, page_size=200))).items
    by_state: dict[str, int] = {}
    for incident in incidents:
        state = incident.get("state") or "unknown"
        by_state[state] = by_state.get(state, 0) + 1
    item = ProcessSnapshot(process_name=process_name, record_type="incident", metrics={"open_by_state": by_state, "captured_at": datetime.now(timezone.utc).isoformat()})
    return await repos.process_snapshots.create(item.model_dump(mode="json"))
