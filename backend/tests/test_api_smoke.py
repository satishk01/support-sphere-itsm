import os

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app


def client_for(tmp_path):
    os.environ["SQLITE_PATH"] = str(tmp_path / "api-test.db")
    os.environ["DB_BACKEND"] = "sqlite"
    os.environ["SEED_DEMO_DATA"] = "true"
    os.environ["SMTP_HOST"] = ""
    get_settings.cache_clear()
    return TestClient(create_app())


def login(client, email="admin@example.com", tenant=None):
    payload = {"email": email, "password": "Password123!"}
    if tenant:
        payload["tenant"] = tenant
    response = client.post("/api/v1/auth/login", json=payload)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_incident_catalog_change_and_ai_flow(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        incident_response = client.post("/api/v1/incidents", headers=headers, json={"subject": "Network outage", "description": "All users are down", "impact": "high", "urgency": "high"})
        assert incident_response.status_code == 201, incident_response.text
        incident = incident_response.json()
        assert incident["priority"] == "1"
        assert incident["sla_instances"]
        routed = client.post("/api/v1/incidents", headers=headers, json={"subject": "VPN outage", "description": "Site connectivity down", "category": "Network", "impact": "high", "urgency": "high"})
        assert routed.status_code == 201, routed.text
        assert routed.json()["assignment_group_id"]
        assert routed.json()["assignee_id"]

        assert client.post(f"/api/v1/incidents/{incident['id']}/work-notes", headers=headers, json={"note": "Investigating"}).status_code == 200
        resolved = client.post(f"/api/v1/incidents/{incident['id']}/resolve", headers=headers, json={"resolution_notes": "Restarted network service"})
        assert resolved.status_code == 200
        assert resolved.json()["state"] == "resolved"
        reopened = client.post(f"/api/v1/incidents/{incident['id']}/reopen", headers=headers)
        assert reopened.status_code == 200
        assert reopened.json()["state"] == "in_progress"

        open_incidents = client.get("/api/v1/incidents?open=true", headers=headers)
        assert open_incidents.status_code == 200
        assert all(x["state"] not in {"resolved", "closed"} for x in open_incidents.json()["items"])
        unassigned = client.get("/api/v1/incidents?unassigned=true", headers=headers)
        assert unassigned.status_code == 200
        assert unassigned.json()["items"]
        assert all(not x.get("assignee_id") for x in unassigned.json()["items"])

        users = client.get("/api/v1/users", headers=headers).json()["items"]
        agent = next(x for x in users if x["email"] == "agent@example.com")
        assigned = client.post(f"/api/v1/incidents/{incident['id']}/assign", headers=headers, json={"assignee_id": agent["id"]})
        assert assigned.status_code == 200
        agent_headers = login(client, "agent@example.com")
        notifications = client.get("/api/v1/notifications", headers=agent_headers)
        assert notifications.status_code == 200
        assignment_notifications = [x for x in notifications.json()["items"] if "assigned" in x["message"]]
        assert assignment_notifications
        read_response = client.post(f"/api/v1/notifications/{assignment_notifications[0]['id']}/read", headers=agent_headers)
        assert read_response.status_code == 200
        assert read_response.json()["read"] is True

        catalog = client.get("/api/v1/catalog", headers=headers)
        assert catalog.status_code == 200
        item = next(x for x in catalog.json()["items"] if x["name"] == "New Laptop")
        invalid_request = client.post("/api/v1/requests", headers=headers, json={"catalog_item_id": item["id"], "variables": {}})
        assert invalid_request.status_code == 400
        request_response = client.post("/api/v1/requests", headers=headers, json={"catalog_item_id": item["id"], "variables": {"device_type": "Windows laptop", "business_justification": "New hire"}})
        assert request_response.status_code == 201, request_response.text
        req = request_response.json()
        assert req["sla_instances"]
        assert req["items"]
        requested_item = req["items"][0]
        assert requested_item["number"].startswith("RITM")
        item_detail = client.get(f"/api/v1/requested-items/{requested_item['id']}", headers=headers)
        assert item_detail.status_code == 200
        assert item_detail.json()["tasks"]

        comment = client.post("/api/v1/activities", headers=headers, json={"record_type": "request", "record_id": req["id"], "body": "Customer-visible update"})
        assert comment.status_code == 201, comment.text
        activities = client.get("/api/v1/activities", headers=headers, params={"record_type": "request", "record_id": req["id"]})
        assert activities.status_code == 200
        assert any(x["body"] == "Customer-visible update" for x in activities.json()["items"])

        attachment = client.post("/api/v1/attachments", headers=headers, json={"record_type": "request", "record_id": req["id"], "filename": "proof.txt", "content_type": "text/plain", "content_base64": "aGVsbG8="})
        assert attachment.status_code == 201, attachment.text
        download = client.get(f"/api/v1/attachments/{attachment.json()['id']}/download", headers=headers)
        assert download.status_code == 200
        assert download.content == b"hello"

        admin = next(x for x in users if x["email"] == "admin@example.com")
        approval = client.post("/api/v1/approvals", headers=headers, json={"record_type": "requested_item", "record_id": requested_item["id"], "approver_id": admin["id"]})
        assert approval.status_code == 201, approval.text
        decision = client.post(f"/api/v1/approvals/{approval.json()['id']}/decision", headers=headers, json={"decision": "approved", "comments": "Approved in test"})
        assert decision.status_code == 200, decision.text

        assert client.post(f"/api/v1/requests/{req['id']}/approve", headers=headers).status_code == 200
        completed_item = client.patch(f"/api/v1/requested-items/{requested_item['id']}", headers=headers, json={"state": "completed"})
        assert completed_item.status_code == 200, completed_item.text
        synced_request = client.get(f"/api/v1/requests/{req['id']}", headers=headers)
        assert synced_request.status_code == 200
        assert synced_request.json()["state"] == "completed"

        change_response = client.post("/api/v1/changes", headers=headers, json={"subject": "Patch server", "description": "Security patch"})
        assert change_response.status_code == 201
        change = change_response.json()
        assert client.post(f"/api/v1/changes/{change['id']}/submit", headers=headers).status_code == 200
        assert client.post(f"/api/v1/changes/{change['id']}/implement", headers=headers).status_code == 400
        assert client.post(f"/api/v1/changes/{change['id']}/approve", headers=headers).status_code == 200
        assert client.post(f"/api/v1/changes/{change['id']}/implement", headers=headers).status_code == 200

        triage = client.post("/api/v1/ai/triage", headers=headers, json={"subject": "VPN is down", "description": "network outage"})
        assert triage.status_code == 200
        assert triage.json()["category"] == "Network"

        surveys = client.get("/api/v1/surveys", headers=headers)
        assert surveys.status_code == 200
        survey = surveys.json()["items"][0]
        feedback = client.post("/api/v1/survey-responses", headers=headers, json={"survey_id": survey["id"], "record_type": "incident", "record_id": incident["id"], "rating": 5, "comments": "Fast resolution"})
        assert feedback.status_code == 201, feedback.text
        improvement = client.post("/api/v1/improvements", headers=headers, json={"title": "Reduce VPN repeat incidents", "state": "assessing"})
        assert improvement.status_code == 201, improvement.text
        release = client.post("/api/v1/releases", headers=headers, json={"name": "January service pack", "version": "2026.01", "state": "planned"})
        assert release.status_code == 201, release.text
        source = client.post("/api/v1/discovery-sources", headers=headers, json={"name": "Cloud inventory", "type": "api", "endpoint": "collector://cloud-inventory"})
        assert source.status_code == 201, source.text
        alert = client.post("/api/v1/alerts", headers=headers, json={"source": "monitor", "severity": "high", "title": "Database latency elevated"})
        assert alert.status_code == 201, alert.text
        assert client.post(f"/api/v1/alerts/{alert.json()['id']}/acknowledge", headers=headers).status_code == 200

        metrics = client.get("/api/v1/metrics/overview", headers=headers)
        assert metrics.status_code == 200
        assert metrics.json()["open_incidents"] >= 1


def test_automation_reporting_integrations_and_itom(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        users = client.get("/api/v1/users", headers=headers).json()["items"]
        admin = next(x for x in users if x["email"] == "admin@example.com")
        manager = next(x for x in users if x["email"] == "manager@example.com")

        rule = client.post("/api/v1/workflow-rules", headers=headers, json={
            "name": "Triage hardware incidents",
            "record_type": "incident",
            "trigger": "on_create",
            "conditions": {"category": "Hardware"},
            "actions": [
                {"type": "set_fields", "fields": {"state": "triage"}},
                {"type": "create_task", "subject": "Check {{number}}", "due_minutes": 60},
            ],
        })
        assert rule.status_code == 201, rule.text
        incident = client.post("/api/v1/incidents", headers=headers, json={"subject": "Docking station failed", "category": "Hardware", "impact": "medium", "urgency": "medium"})
        assert incident.status_code == 201, incident.text
        incident = incident.json()
        incident = client.get(f"/api/v1/incidents/{incident['id']}", headers=headers).json()
        assert incident["state"] == "triage"
        executions = client.get("/api/v1/workflow-executions", headers=headers, params={"record_id": incident["id"]})
        assert executions.status_code == 200
        assert any(item["status"] == "success" for item in executions.json()["items"])
        tasks = client.get("/api/v1/tasks", headers=headers, params={"parent_id": incident["id"]})
        assert any(item["subject"] == f"Check {incident['number']}" for item in tasks.json()["items"])

        flow = client.post("/api/v1/approval-flows", headers=headers, json={
            "name": "Access incident review",
            "record_type": "incident",
            "stages": [
                {"name": "Manager review", "approver_id": manager["id"]},
                {"name": "Owner review", "approver_id": admin["id"]},
            ],
        })
        assert flow.status_code == 201, flow.text
        approval_rule = client.post("/api/v1/workflow-rules", headers=headers, json={
            "name": "Access approval flow",
            "record_type": "incident",
            "trigger": "on_create",
            "conditions": {"category": "Access"},
            "actions": [{"type": "request_approval_flow", "flow_id": flow.json()["id"]}],
        })
        assert approval_rule.status_code == 201
        access_incident = client.post("/api/v1/incidents", headers=headers, json={"subject": "Access review needed", "category": "Access", "impact": "medium", "urgency": "medium"}).json()
        approvals = client.get("/api/v1/approvals", headers=headers, params={"record_type": "incident", "record_id": access_incident["id"], "state": "requested"})
        assert approvals.status_code == 200
        first = approvals.json()["items"][0]
        assert first["stage"] == "Manager review"
        decision = client.post(f"/api/v1/approvals/{first['id']}/decision", headers=headers, json={"decision": "approved"})
        assert decision.status_code == 200
        approvals = client.get("/api/v1/approvals", headers=headers, params={"record_type": "incident", "record_id": access_incident["id"], "state": "requested"})
        assert approvals.json()["items"][0]["stage"] == "Owner review"

        report = client.post("/api/v1/reports", headers=headers, json={
            "name": "Incidents by state",
            "record_type": "incident",
            "filters": {},
            "group_by": "state",
            "metrics": ["count", "avg_priority"],
            "columns": ["number", "subject", "state"],
        })
        assert report.status_code == 201, report.text
        report = report.json()
        run = client.post(f"/api/v1/reports/{report['id']}/run", headers=headers)
        assert run.status_code == 200, run.text
        assert run.json()["total"] >= 2
        export = client.get(f"/api/v1/reports/{report['id']}/export", headers=headers)
        assert export.status_code == 200
        assert "key,count" in export.text

        endpoint = client.post("/api/v1/integration-endpoints", headers=headers, json={
            "name": "Ops email",
            "channel": "smtp",
            "event_types": ["incident.*"],
            "to_addresses": ["ops@example.com"],
            "template": "{{event_type}} for {{record_id}}",
        })
        assert endpoint.status_code == 201, endpoint.text
        test_delivery = client.post(f"/api/v1/integration-endpoints/{endpoint.json()['id']}/test", headers=headers)
        assert test_delivery.status_code == 200
        assert test_delivery.json()["status"] == "skipped"
        deliveries = client.get("/api/v1/integration-deliveries", headers=headers, params={"endpoint_id": endpoint.json()["id"]})
        assert deliveries.status_code == 200
        assert deliveries.json()["items"]

        inbound = client.post("/api/v1/inbound-emails", headers=headers, json={
            "mailbox": "support",
            "sender": "customer@example.com",
            "subject": "Email service outage",
            "body": "Users cannot sign in to email.",
            "parsed_fields": {"category": "Software"},
        })
        assert inbound.status_code == 201, inbound.text
        assert inbound.json()["result"]["action"] == "incident_created"

        discovery = client.post("/api/v1/discovery-sources", headers=headers, json={
            "name": "Simulated fleet",
            "type": "simulation",
            "config": {"count": 2, "prefix": "sim-node", "resource_type": "server", "promote_to_ci": True},
        })
        assert discovery.status_code == 201, discovery.text
        discovery = discovery.json()
        run = client.post(f"/api/v1/discovery-sources/{discovery['id']}/run", headers=headers)
        assert run.status_code == 202, run.text
        assert run.json()["status"] == "completed"
        assert run.json()["discovered_count"] == 2
        resources = client.get("/api/v1/discovered-resources", headers=headers, params={"source_id": discovery["id"]})
        assert len(resources.json()["items"]) == 2
        assert all(item["ci_id"] for item in resources.json()["items"])

        cloud = client.post("/api/v1/discovery-sources", headers=headers, json={
            "name": "Cloud connector",
            "type": "cloud",
            "credentials_ref": "demo-cloud",
            "config": {"provider": "generic", "simulate": True, "count": 1, "prefix": "cloud-node", "resource_type": "cloud_instance"},
        })
        assert cloud.status_code == 201
        cloud_run = client.post(f"/api/v1/discovery-sources/{cloud.json()['id']}/run", headers=headers)
        assert cloud_run.status_code == 202
        assert cloud_run.json()["discovered_count"] == 1

        imported = client.post(f"/api/v1/discovery-sources/{discovery['id']}/import", headers=headers, json={
            "resources": [{"external_id": "import-1", "name": "imported-db", "resource_type": "database", "attributes": {"environment": "test"}}]
        })
        assert imported.status_code == 201
        assert imported.json()["discovered_count"] == 1

        alert = client.post("/api/v1/alerts", headers=headers, json={"source": "monitor", "severity": "high", "title": "CPU saturated", "dedupe_key": "cpu-node-1", "auto_create_incident": True})
        assert alert.status_code == 201, alert.text
        alert = alert.json()
        assert alert["incident_id"]
        duplicate = client.post("/api/v1/alerts", headers=headers, json={"source": "monitor", "severity": "high", "title": "CPU saturated", "dedupe_key": "cpu-node-1"})
        assert duplicate.status_code == 201
        assert duplicate.json()["id"] == alert["id"]
        assert duplicate.json()["occurrence_count"] == 2


def test_tenant_provisioning_and_isolation(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        current = client.get("/api/v1/tenants/current", headers=headers)
        assert current.status_code == 200
        assert current.json()["slug"] == "default"

        created = client.post("/api/v1/tenants", headers=headers, json={
            "name": "Acme Corp",
            "slug": "acme",
            "plan": "enterprise",
            "admin_name": "Acme Admin",
            "admin_email": "acme-admin@example.com",
            "admin_password": "Password123!",
        })
        assert created.status_code == 201, created.text
        tenant = created.json()["tenant"]
        assert tenant["slug"] == "acme"

        acme_headers = login(client, "acme-admin@example.com", tenant="acme")
        incident = client.post("/api/v1/incidents", headers=acme_headers, json={"subject": "Acme-only outage", "description": "Tenant-scoped incident", "impact": "medium", "urgency": "medium"})
        assert incident.status_code == 201, incident.text
        incident_id = incident.json()["id"]

        acme_incidents = client.get("/api/v1/incidents", headers=acme_headers)
        assert acme_incidents.status_code == 200
        assert all(item["tenant_id"] == tenant["id"] for item in acme_incidents.json()["items"])
        assert any(item["id"] == incident_id for item in acme_incidents.json()["items"])

        assert client.get(f"/api/v1/incidents/{incident_id}", headers=headers).status_code == 404
        usage = client.get(f"/api/v1/tenants/{tenant['id']}/usage", headers=headers)
        assert usage.status_code == 200
        assert usage.json()["counts"]["incidents"] == 1


def test_scheduled_report_and_job_execution(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        report = client.post("/api/v1/reports", headers=headers, json={"name": "Scheduled incident count", "record_type": "incident", "metrics": ["count"], "chart_type": "bar"})
        assert report.status_code == 201, report.text
        job = client.post("/api/v1/scheduled-jobs", headers=headers, json={"name": "Run incident report", "job_type": "report_run", "interval_seconds": 300, "config": {"report_id": report.json()["id"]}})
        assert job.status_code == 201, job.text
        run = client.post(f"/api/v1/scheduled-jobs/{job.json()['id']}/run", headers=headers)
        assert run.status_code == 200, run.text
        assert run.json()["last_status"] == "success"
        executions = client.get("/api/v1/job-executions", headers=headers, params={"job_id": job.json()["id"]})
        assert executions.status_code == 200
        assert executions.json()["items"][0]["status"] == "success"
        report_runs = client.get("/api/v1/report-executions", headers=headers, params={"report_id": report.json()["id"]})
        assert report_runs.status_code == 200
        assert report_runs.json()["items"][0]["total"] >= 1


def test_visual_flow_execution(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        flow = client.post("/api/v1/workflow-flows", headers=headers, json={
            "name": "Hardware triage flow",
            "record_type": "incident",
            "trigger": "on_create",
            "conditions": {"category": "Hardware"},
            "entry_node_id": "set-state",
            "nodes": [
                {"id": "set-state", "type": "action", "actions": [{"type": "set_fields", "fields": {"state": "triage"}}]},
                {"id": "finish", "type": "end"},
            ],
            "edges": [{"from": "set-state", "to": "finish"}],
        })
        assert flow.status_code == 201, flow.text
        incident = client.post("/api/v1/incidents", headers=headers, json={"subject": "Flow triage", "category": "Hardware", "impact": "medium", "urgency": "medium"})
        assert incident.status_code == 201, incident.text
        incident = client.get(f"/api/v1/incidents/{incident.json()['id']}", headers=headers).json()
        assert incident["state"] == "triage"
        runs = client.get("/api/v1/workflow-flow-runs", headers=headers, params={"flow_id": flow.json()["id"], "record_id": incident["id"]})
        assert runs.status_code == 200
        assert runs.json()["items"][0]["status"] == "completed"


def test_catalog_variable_sets_policies_and_cart(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        variable_set = client.post("/api/v1/catalog-variable-sets", headers=headers, json={
            "name": "Access details",
            "variables": [{"name": "business_reason", "label": "Business reason", "type": "textarea", "required": True}],
        })
        assert variable_set.status_code == 201, variable_set.text
        item = client.post("/api/v1/catalog", headers=headers, json={
            "name": "Privileged Access",
            "short_description": "Request privileged application access",
            "category": "Access",
            "variable_set_ids": [variable_set.json()["id"]],
            "price": 25,
        })
        assert item.status_code == 201, item.text
        item = item.json()
        form = client.post(f"/api/v1/catalog/{item['id']}/form", headers=headers, json={"variables": {}})
        assert form.status_code == 200
        assert any(variable["name"] == "business_reason" and variable["required"] for variable in form.json()["variables"])

        missing = client.post("/api/v1/requests/cart", headers=headers, json={"items": [{"catalog_item_id": item["id"], "variables": {}}]})
        assert missing.status_code == 400
        checkout = client.post("/api/v1/requests/cart", headers=headers, json={
            "subject": "Access cart",
            "items": [{"catalog_item_id": item["id"], "variables": {"business_reason": "Quarterly administration"}}],
        })
        assert checkout.status_code == 201, checkout.text
        assert checkout.json()["item_ids"] == [item["id"]]
        assert checkout.json()["total_price"] == 25

        bundle = client.post("/api/v1/catalog-bundles", headers=headers, json={"name": "Privileged access bundle", "item_ids": [item["id"]]})
        assert bundle.status_code == 201, bundle.text
        bundled = client.post(f"/api/v1/catalog-bundles/{bundle.json()['id']}/checkout", headers=headers, json={"variables": {item["id"]: {"business_reason": "Bundled request"}}})
        assert bundled.status_code == 201, bundled.text
        assert bundled.json()["bundle_id"] == bundle.json()["id"]

        producer = client.post("/api/v1/catalog", headers=headers, json={
            "name": "Report an outage",
            "short_description": "Create an incident from the portal",
            "item_type": "record_producer",
            "target_record_type": "incident",
            "variable_schema": [{"name": "subject", "label": "Subject", "type": "text", "required": True}],
        })
        assert producer.status_code == 201, producer.text
        produced = client.post("/api/v1/requests", headers=headers, json={"catalog_item_id": producer.json()["id"], "variables": {"subject": "Portal outage"}})
        assert produced.status_code == 201, produced.text
        assert produced.json()["record_type"] == "incident"
        assert produced.json()["record"]["number"].startswith("INC")


def test_dashboards_subscriptions_and_unified_search(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        users = client.get("/api/v1/users", headers=headers).json()["items"]
        admin = next(item for item in users if item["email"] == "admin@example.com")
        report = client.post("/api/v1/reports", headers=headers, json={"name": "Dashboard incidents", "record_type": "incident", "group_by": "state", "metrics": ["count"], "chart_type": "bar", "shared": True})
        assert report.status_code == 201, report.text
        report = report.json()

        dashboard = client.post("/api/v1/dashboards", headers=headers, json={"name": "Operations overview", "shared": True})
        assert dashboard.status_code == 201, dashboard.text
        dashboard = dashboard.json()
        widget = client.post("/api/v1/dashboard-widgets", headers=headers, json={"dashboard_id": dashboard["id"], "title": "Incidents by state", "type": "report", "report_id": report["id"], "position": {"x": 0, "y": 0, "w": 6, "h": 4}})
        assert widget.status_code == 201, widget.text
        rendered = client.get(f"/api/v1/dashboards/{dashboard['id']}", headers=headers)
        assert rendered.status_code == 200, rendered.text
        assert rendered.json()["widgets"][0]["result"]["groups"]

        subscription = client.post("/api/v1/report-subscriptions", headers=headers, json={"report_id": report["id"], "recipient_user_ids": [admin["id"]], "interval_seconds": 3600})
        assert subscription.status_code == 201, subscription.text
        delivered = client.post(f"/api/v1/report-subscriptions/{subscription.json()['id']}/run", headers=headers)
        assert delivered.status_code == 200, delivered.text
        notifications = client.get("/api/v1/notifications", headers=headers)
        assert notifications.status_code == 200
        assert any("Dashboard incidents" in item["message"] for item in notifications.json()["items"])

        search = client.get("/api/v1/search", headers=headers, params={"q": "VPN"})
        assert search.status_code == 200, search.text
        assert search.json()["total"] >= 1
        assert "incident" in search.json()["facets"]


def test_integration_secrets_and_inline_import(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        secret = client.post("/api/v1/integration-secrets", headers=headers, json={"name": "SMTP credential", "secret_type": "generic", "value": "super-secret"})
        assert secret.status_code == 201, secret.text
        assert "value" not in secret.json()
        assert "value_ciphertext" not in secret.json()

        definition = client.post("/api/v1/import-definitions", headers=headers, json={
            "name": "Incident import",
            "source_type": "inline",
            "target_record_type": "incident",
            "transform_map": {"subject": "title", "description": "details", "state": "state"},
            "rows": [{"title": "Imported outage", "details": "Created by import", "state": "new"}],
        })
        assert definition.status_code == 201, definition.text
        run = client.post(f"/api/v1/import-definitions/{definition.json()['id']}/run", headers=headers)
        assert run.status_code == 202, run.text
        assert run.json()["created_count"] == 1
        incidents = client.get("/api/v1/incidents", headers=headers, params={"q": "Imported outage"})
        assert incidents.status_code == 200
        assert any(item["subject"] == "Imported outage" for item in incidents.json()["items"])


def test_itom_correlation_reconciliation_and_service_maps(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)

        rule = client.post("/api/v1/reconciliation-rules", headers=headers, json={
            "name": "Serial match",
            "match_fields": ["serial", "external_id"],
            "priority": 10,
        })
        assert rule.status_code == 201, rule.text

        source = client.post("/api/v1/discovery-sources", headers=headers, json={
            "name": "Import reconciler",
            "type": "import",
            "config": {"promote_to_ci": True},
        })
        assert source.status_code == 201, source.text
        source_id = source.json()["id"]

        first = client.post(f"/api/v1/discovery-sources/{source_id}/import", headers=headers, json={
            "resources": [{"external_id": "ext-1", "name": "db-server", "resource_type": "server", "attributes": {"serial": "SN-42"}}],
        })
        assert first.status_code == 201, first.text
        assert len(first.json()["created_ci_ids"]) == 1
        ci_id = first.json()["created_ci_ids"][0]

        second = client.post(f"/api/v1/discovery-sources/{source_id}/import", headers=headers, json={
            "resources": [{"external_id": "ext-2", "name": "db-server-renamed", "resource_type": "server", "attributes": {"serial": "SN-42"}}],
        })
        assert second.status_code == 201, second.text
        assert ci_id in second.json()["updated_ci_ids"]

        app_ci = client.post("/api/v1/cis", headers=headers, json={"name": "map-app", "ci_class": "application", "relationships": [{"type": "runs_on", "target_ci_id": ci_id}]})
        assert app_ci.status_code == 201, app_ci.text
        service_map = client.post("/api/v1/service-maps", headers=headers, json={"name": "App map", "root_ci_id": app_ci.json()["id"], "depth": 2})
        assert service_map.status_code == 201, service_map.text
        node_ids = {node["id"] for node in service_map.json()["nodes"]}
        assert {app_ci.json()["id"], ci_id} <= node_ids
        assert any(edge["type"] == "runs_on" for edge in service_map.json()["edges"])

        suppress = client.post("/api/v1/alert-rules", headers=headers, json={
            "name": "Suppress info",
            "conditions": {"severity": "info"},
            "action": "suppress",
            "priority": 5,
        })
        assert suppress.status_code == 201, suppress.text
        group = client.post("/api/v1/alert-rules", headers=headers, json={
            "name": "Group by CI",
            "conditions": {"severity": "critical"},
            "action": "group",
            "group_key_template": "{ci_id}",
            "priority": 10,
        })
        assert group.status_code == 201, group.text

        info_alert = client.post("/api/v1/alerts", headers=headers, json={"source": "nagios", "severity": "info", "title": "Low noise", "ci_id": ci_id})
        assert info_alert.status_code == 201, info_alert.text
        assert info_alert.json()["suppressed"] is True
        assert info_alert.json()["state"] == "suppressed"

        first_critical = client.post("/api/v1/alerts", headers=headers, json={"source": "nagios", "severity": "critical", "title": "CPU spike", "ci_id": ci_id})
        assert first_critical.status_code == 201, first_critical.text
        second_critical = client.post("/api/v1/alerts", headers=headers, json={"source": "nagios", "severity": "critical", "title": "CPU spike again", "ci_id": ci_id})
        assert second_critical.status_code == 201, second_critical.text
        assert second_critical.json()["state"] == "grouped"
        assert second_critical.json()["parent_alert_id"] == first_critical.json()["id"]

        connector = client.post("/api/v1/monitoring-connectors", headers=headers, json={"name": "Prometheus", "connector_type": "prometheus", "field_map": {"title": "alertname"}})
        assert connector.status_code == 201, connector.text
        connectors = client.get("/api/v1/monitoring-connectors", headers=headers)
        assert connectors.status_code == 200
        assert any(item["name"] == "Prometheus" for item in connectors.json()["items"])


def test_governance_procurement_and_commercial_endpoints(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)

        template = client.post("/api/v1/change-templates", headers=headers, json={"name": "Restart service", "fields": {"subject": "Restart app"}, "risk": "low", "auto_approve": True})
        assert template.status_code == 201, template.text
        change = client.post(f"/api/v1/change-templates/{template.json()['id']}/instantiate", headers=headers)
        assert change.status_code == 201, change.text
        assert change.json()["type"] == "standard"
        assert change.json()["state"] == "approved"

        risk = client.post(f"/api/v1/changes/{change.json()['id']}/assess-risk", headers=headers, json={"answers": {"production_impact": 8, "tested": 2}})
        assert risk.status_code == 200, risk.text
        assert risk.json()["risk_score"] is not None

        cab = client.post("/api/v1/cab-meetings", headers=headers, json={"name": "Weekly CAB", "scheduled_at": "2030-01-01T10:00:00Z"})
        assert cab.status_code == 201, cab.text
        scheduled = client.post(f"/api/v1/changes/{change.json()['id']}/schedule-cab", headers=headers, json={"cab_meeting_id": cab.json()["id"]})
        assert scheduled.status_code == 200, scheduled.text
        meeting = client.get(f"/api/v1/cab-meetings/{cab.json()['id']}", headers=headers)
        assert change.json()["id"] in meeting.json()["change_ids"]

        problem = client.post("/api/v1/problems", headers=headers, json={"subject": "DB keeps failing"})
        problem_id = problem.json()["id"]
        rca = client.patch(f"/api/v1/problems/{problem_id}/rca", headers=headers, json={"rca": {"five_whys": ["disk full"]}, "root_cause": "Log rotation missing", "workaround": "Clear logs"})
        assert rca.status_code == 200, rca.text
        article = client.post(f"/api/v1/problems/{problem_id}/publish-known-error", headers=headers)
        assert article.status_code == 201, article.text
        assert article.json()["status"] == "published"
        candidates = client.get("/api/v1/problems/candidates", headers=headers)
        assert candidates.status_code == 200

        stockroom = client.post("/api/v1/stockrooms", headers=headers, json={"name": "HQ"})
        assert stockroom.status_code == 201, stockroom.text
        order = client.post("/api/v1/purchase-orders", headers=headers, json={"lines": [{"name": "Laptop", "quantity": 2, "unit_cost": 1000}]})
        assert order.status_code == 201, order.text
        assert order.json()["total_cost"] == 2000
        received = client.post(f"/api/v1/purchase-orders/{order.json()['id']}/receive", headers=headers, json={"stockroom_id": stockroom.json()["id"]})
        assert received.status_code == 200, received.text
        assert len(received.json()["created_asset_ids"]) == 2

        transfer = client.post("/api/v1/transfer-orders", headers=headers, json={"asset_id": received.json()["created_asset_ids"][0], "to_stockroom_id": stockroom.json()["id"]})
        assert transfer.status_code == 201, transfer.text
        shipped = client.post(f"/api/v1/transfer-orders/{transfer.json()['id']}/ship", headers=headers)
        assert shipped.status_code == 200
        got = client.post(f"/api/v1/transfer-orders/{transfer.json()['id']}/receive", headers=headers)
        assert got.json()["status"] == "received"

        entitlement = client.post("/api/v1/software-entitlements", headers=headers, json={"name": "Laptop OS", "product": "Laptop", "licenses_purchased": 5})
        reconciled = client.post(f"/api/v1/software-entitlements/{entitlement.json()['id']}/reconcile", headers=headers)
        assert reconciled.status_code == 200
        assert reconciled.json()["licenses_allocated"] >= 2

        kb_template = client.post("/api/v1/knowledge-templates", headers=headers, json={"name": "How-to", "body_template": "## Steps"})
        draft = client.post(f"/api/v1/knowledge-templates/{kb_template.json()['id']}/instantiate", headers=headers, json={"title": "VPN reset"})
        assert draft.status_code == 201, draft.text
        published = client.post(f"/api/v1/kb/{draft.json()['id']}/publish", headers=headers)
        assert published.json()["version"] == 2
        versions = client.get(f"/api/v1/kb/{draft.json()['id']}/versions", headers=headers)
        assert len(versions.json()["items"]) == 1

        metrics = client.get("/api/v1/ops/metrics", headers=headers)
        assert metrics.status_code == 200, metrics.text
        assert metrics.json()["requests_total"] > 0

        tenant = client.get("/api/v1/tenants/current", headers=headers)
        usage = client.get(f"/api/v1/tenants/{tenant.json()['id']}/usage", headers=headers)
        assert usage.status_code == 200
        assert usage.json()["counts"]["incidents"] >= 0
        onboarding = client.get(f"/api/v1/tenants/{tenant.json()['id']}/onboarding", headers=headers)
        assert onboarding.status_code == 200
        export = client.get(f"/api/v1/tenants/{tenant.json()['id']}/export", headers=headers)
        assert export.status_code == 200
        assert "incidents" in export.json()["collections"]


def test_ai_copilot_and_analytics(tmp_path):
    with client_for(tmp_path) as client:
        headers = login(client)
        incident = client.get("/api/v1/incidents", headers=headers).json()["items"][0]
        number = incident["number"]

        lookup = client.post("/api/v1/ai/copilot/chat", headers=headers, json={"message": f"what is {number}?"})
        assert lookup.status_code == 200, lookup.text
        assert number in lookup.json()["answer"]
        assert lookup.json()["references"]

        analytics = client.post("/api/v1/ai/copilot/chat", headers=headers, json={"message": "open incidents by state"})
        assert analytics.status_code == 200, analytics.text
        assert analytics.json()["data"]["groups"]

        insights_chat = client.post("/api/v1/ai/copilot/chat", headers=headers, json={"message": "show me operational insights"})
        assert insights_chat.status_code == 200, insights_chat.text
        assert "insights" in insights_chat.json()["data"]

        draft = client.post("/api/v1/ai/copilot/chat", headers=headers, json={"message": "create an incident for the VPN outage"})
        assert draft.status_code == 200, draft.text
        assert draft.json()["suggested_ticket"]["subject"]

        ask = client.post("/api/v1/ai/analytics/ask", headers=headers, json={"question": "open incidents by priority"})
        assert ask.status_code == 200, ask.text
        assert ask.json()["total"] >= 1
        assert ask.json()["groups"]

        breached = client.post("/api/v1/ai/analytics/ask", headers=headers, json={"question": "breached incidents"})
        assert breached.status_code == 200, breached.text

        insights = client.get("/api/v1/ai/analytics/insights", headers=headers)
        assert insights.status_code == 200
        assert isinstance(insights.json()["items"], list)
