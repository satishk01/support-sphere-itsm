from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.crud import get_or_404, patch_record
from app.api.deps import agent_roles, admin_roles, get_repos, manager_roles
from app.domain.enums import ArticleStatus, ChangeState, ChangeType, Risk
from app.domain.models import (
    Asset,
    CABMeeting,
    Change,
    ChangeTemplate,
    KnowledgeArticle,
    KnowledgeTemplate,
    PurchaseOrder,
    SoftwareEntitlement,
    StockRoom,
    TransferOrder,
)
from app.domain.query import query_spec
from app.services.workflow import apply_assignment_rules, audit, create_sla_instances, next_number, notify, refresh_sla_instances

router = APIRouter(tags=["governance"])


class ChangeTemplateIn(BaseModel):
    name: str
    description: str = ""
    fields: dict[str, Any] = {}
    risk: Risk = Risk.LOW
    auto_approve: bool = True
    requires_cab: bool = False
    active: bool = True


class CABMeetingIn(BaseModel):
    name: str
    scheduled_at: datetime
    agenda: str = ""
    change_ids: list[str] = []
    attendee_ids: list[str] = []
    status: str = "scheduled"
    notes: str = ""
    active: bool = True


class RiskAssessmentIn(BaseModel):
    answers: dict[str, int] = {}


class PIRIn(BaseModel):
    notes: str
    successful: bool = True


class RCAIn(BaseModel):
    rca: dict[str, Any] = {}
    root_cause: str | None = None
    workaround: str | None = None


class PurchaseOrderIn(BaseModel):
    vendor_id: str | None = None
    status: str = "draft"
    lines: list[dict[str, Any]] = []
    active: bool = True


class StockRoomIn(BaseModel):
    name: str
    location: str = ""
    active: bool = True


class TransferOrderIn(BaseModel):
    asset_id: str
    from_stockroom_id: str | None = None
    to_stockroom_id: str | None = None
    active: bool = True


class SoftwareEntitlementIn(BaseModel):
    name: str
    product: str = ""
    vendor_id: str | None = None
    contract_id: str | None = None
    license_metric: str = "per_device"
    licenses_purchased: int = 0
    licenses_allocated: int = 0
    expires_at: datetime | None = None
    active: bool = True


class KnowledgeTemplateIn(BaseModel):
    name: str
    body_template: str = ""
    category: str = "General"
    active: bool = True


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---- Standard change templates ----


@router.get("/change-templates")
async def list_change_templates(repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.change_templates.list(query_spec(filters={"active": True}, page_size=200))


@router.post("/change-templates", status_code=201)
async def create_change_template(payload: ChangeTemplateIn, repos=Depends(get_repos), user=Depends(manager_roles)):
    return await repos.change_templates.create(ChangeTemplate(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/change-templates/{template_id}")
async def patch_change_template(template_id: str, payload: dict, repos=Depends(get_repos), user=Depends(manager_roles)):
    await get_or_404(repos.change_templates, template_id, "Change template")
    return await repos.change_templates.update(template_id, payload)


@router.post("/change-templates/{template_id}/instantiate", status_code=201)
async def instantiate_change_template(template_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    template = await get_or_404(repos.change_templates, template_id, "Change template")
    data = {**(template.get("fields") or {})}
    data.pop("number", None)
    data.setdefault("subject", template["name"])
    data.setdefault("description", template.get("description", ""))
    data["type"] = ChangeType.STANDARD.value
    data["risk"] = template.get("risk", Risk.LOW.value)
    data["standard_change_template_id"] = template_id
    obj = Change(**data, number=await next_number(repos.changes, "CHG"), requester_id=user["id"], priority="3")
    change_data = obj.model_dump(mode="json")
    if template.get("auto_approve"):
        change_data["state"] = ChangeState.APPROVED.value
    await apply_assignment_rules(repos, "change", change_data)
    change_data["sla_instances"] = await create_sla_instances(repos, "change", change_data["priority"], change_data)
    created = await repos.changes.create(change_data)
    await audit(repos, "change", created["id"], user["id"], "instantiate_template", None, created)
    return created


# ---- Change risk assessment, CAB, and PIR ----


@router.post("/changes/{change_id}/assess-risk")
async def assess_change_risk(change_id: str, payload: RiskAssessmentIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    change = await get_or_404(repos.changes, change_id, "Change")
    base = {"low": 10, "medium": 40, "high": 70}.get(change.get("risk", "medium"), 40)
    answers_score = sum(max(0, min(int(v), 10)) for v in payload.answers.values()) if payload.answers else 0
    impact_bonus = 20 if change.get("impact") == "high" else 10 if change.get("impact") == "medium" else 0
    score = min(100, base + answers_score + impact_bonus)
    risk = "high" if score >= 70 else "medium" if score >= 40 else "low"
    return await patch_record(repos.changes, repos, change_id, {"risk_assessment": payload.answers, "risk_score": score, "risk": risk}, "change", user["id"], "assess_risk")


@router.post("/changes/{change_id}/schedule-cab")
async def schedule_change_cab(change_id: str, payload: dict, repos=Depends(get_repos), user=Depends(agent_roles)):
    meeting_id = payload.get("cab_meeting_id")
    meeting = await get_or_404(repos.cab_meetings, meeting_id, "CAB meeting")
    await get_or_404(repos.changes, change_id, "Change")
    change_ids = list(dict.fromkeys([*meeting.get("change_ids", []), change_id]))
    await repos.cab_meetings.update(meeting_id, {"change_ids": change_ids})
    return await patch_record(repos.changes, repos, change_id, {"cab_meeting_id": meeting_id}, "change", user["id"], "schedule_cab")


@router.post("/changes/{change_id}/complete-pir")
async def complete_change_pir(change_id: str, payload: PIRIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    change = await get_or_404(repos.changes, change_id, "Change")
    if change.get("state") != ChangeState.IMPLEMENTED.value:
        raise HTTPException(400, "Post-implementation review requires an implemented change")
    patch = {"pir_notes": payload.notes, "pir_completed_at": utcnow(), "state": ChangeState.CLOSED.value}
    return await patch_record(repos.changes, repos, change_id, patch, "change", user["id"], "complete_pir")


@router.get("/cab-meetings")
async def list_cab_meetings(status: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.cab_meetings.list(query_spec(filters={"status": status, "active": True}, page_size=200, sort="scheduled_at"))


@router.post("/cab-meetings", status_code=201)
async def create_cab_meeting(payload: CABMeetingIn, repos=Depends(get_repos), user=Depends(manager_roles)):
    return await repos.cab_meetings.create(CABMeeting(**payload.model_dump()).model_dump(mode="json"))


@router.get("/cab-meetings/{meeting_id}")
async def get_cab_meeting(meeting_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    meeting = await get_or_404(repos.cab_meetings, meeting_id, "CAB meeting")
    changes = []
    for change_id in meeting.get("change_ids", []):
        change = await repos.changes.get(change_id)
        if change:
            changes.append(change)
    return {**meeting, "changes": changes}


@router.patch("/cab-meetings/{meeting_id}")
async def patch_cab_meeting(meeting_id: str, payload: dict, repos=Depends(get_repos), user=Depends(manager_roles)):
    await get_or_404(repos.cab_meetings, meeting_id, "CAB meeting")
    return await repos.cab_meetings.update(meeting_id, payload)


@router.post("/cab-meetings/{meeting_id}/complete")
async def complete_cab_meeting(meeting_id: str, payload: dict, repos=Depends(get_repos), user=Depends(manager_roles)):
    await get_or_404(repos.cab_meetings, meeting_id, "CAB meeting")
    return await repos.cab_meetings.update(meeting_id, {"status": "completed", "notes": payload.get("notes", "")})


# ---- Problem RCA and known-error publishing ----


@router.patch("/problems/{problem_id}/rca")
async def update_problem_rca(problem_id: str, payload: RCAIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.problems, problem_id, "Problem")
    patch = {"rca": payload.rca}
    if payload.root_cause is not None:
        patch["root_cause"] = payload.root_cause
    if payload.workaround is not None:
        patch["workaround"] = payload.workaround
    return await patch_record(repos.problems, repos, problem_id, patch, "problem", user["id"], "update_rca")


@router.post("/problems/{problem_id}/publish-known-error", status_code=201)
async def publish_known_error(problem_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    problem = await get_or_404(repos.problems, problem_id, "Problem")
    if not problem.get("root_cause"):
        raise HTTPException(400, "Root cause is required before publishing a known-error article")
    body = f"## Root cause\n{problem['root_cause']}\n\n## Workaround\n{problem.get('workaround') or 'No workaround available yet.'}"
    article = KnowledgeArticle(
        title=f"Known error: {problem['subject']}",
        body=body,
        category="Known Error",
        tags=["known_error"],
        status=ArticleStatus.PUBLISHED,
        author_id=user["id"],
    )
    created_article = await repos.kb_articles.create(article.model_dump(mode="json"))
    await audit(repos, "kb_article", created_article["id"], user["id"], "create", None, created_article)
    await patch_record(repos.problems, repos, problem_id, {"known_error": True, "known_error_article_id": created_article["id"], "workaround_published": bool(problem.get("workaround"))}, "problem", user["id"], "publish_known_error")
    return created_article


# ---- Knowledge lifecycle: templates, versions, review, subscriptions ----


@router.get("/knowledge-templates")
async def list_knowledge_templates(repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.knowledge_templates.list(query_spec(filters={"active": True}, page_size=200))


@router.post("/knowledge-templates", status_code=201)
async def create_knowledge_template(payload: KnowledgeTemplateIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.knowledge_templates.create(KnowledgeTemplate(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/knowledge-templates/{template_id}")
async def patch_knowledge_template(template_id: str, payload: dict, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.knowledge_templates, template_id, "Knowledge template")
    return await repos.knowledge_templates.update(template_id, payload)


@router.post("/knowledge-templates/{template_id}/instantiate", status_code=201)
async def instantiate_knowledge_template(template_id: str, payload: dict, repos=Depends(get_repos), user=Depends(agent_roles)):
    template = await get_or_404(repos.knowledge_templates, template_id, "Knowledge template")
    article = KnowledgeArticle(
        title=payload.get("title") or template["name"],
        body=payload.get("body") or template.get("body_template", ""),
        category=payload.get("category") or template.get("category", "General"),
        author_id=user["id"],
        template_id=template_id,
    )
    return await repos.kb_articles.create(article.model_dump(mode="json"))


@router.post("/kb/{article_id}/submit-review")
async def submit_article_review(article_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.kb_articles, article_id, "Article")
    return await patch_record(repos.kb_articles, repos, article_id, {"status": "review"}, "kb_article", user["id"], "submit_review")


@router.post("/kb/{article_id}/publish")
async def publish_article(article_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    article = await get_or_404(repos.kb_articles, article_id, "Article")
    versions = list(article.get("versions", []))
    versions.append({
        "version": int(article.get("version", 1)),
        "title": article.get("title"),
        "body": article.get("body"),
        "published_at": utcnow(),
        "published_by": user["id"],
    })
    patch = {"status": ArticleStatus.PUBLISHED.value, "versions": versions, "version": int(article.get("version", 1)) + 1}
    updated = await patch_record(repos.kb_articles, repos, article_id, patch, "kb_article", user["id"], "publish")
    for subscriber_id in article.get("subscriber_ids", []):
        await notify(repos, subscriber_id, f"Article '{article['title']}' was updated", "kb_article", article_id)
    return updated


@router.post("/kb/{article_id}/retire")
async def retire_article(article_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.kb_articles, article_id, "Article")
    return await patch_record(repos.kb_articles, repos, article_id, {"status": ArticleStatus.RETIRED.value}, "kb_article", user["id"], "retire")


@router.post("/kb/{article_id}/subscribe")
async def subscribe_article(article_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    article = await get_or_404(repos.kb_articles, article_id, "Article")
    subscribers = list(dict.fromkeys([*article.get("subscriber_ids", []), user["id"]]))
    return await repos.kb_articles.update(article_id, {"subscriber_ids": subscribers})


@router.post("/kb/{article_id}/unsubscribe")
async def unsubscribe_article(article_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    article = await get_or_404(repos.kb_articles, article_id, "Article")
    subscribers = [sid for sid in article.get("subscriber_ids", []) if sid != user["id"]]
    return await repos.kb_articles.update(article_id, {"subscriber_ids": subscribers})


@router.get("/kb/{article_id}/versions")
async def article_versions(article_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    article = await get_or_404(repos.kb_articles, article_id, "Article")
    return {"items": article.get("versions", []), "current_version": article.get("version", 1)}


# ---- Procurement: stockrooms, purchase orders, transfers, entitlements ----


@router.get("/stockrooms")
async def list_stockrooms(repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.stockrooms.list(query_spec(filters={"active": True}, page_size=200))


@router.post("/stockrooms", status_code=201)
async def create_stockroom(payload: StockRoomIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.stockrooms.create(StockRoom(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/stockrooms/{item_id}")
async def patch_stockroom(item_id: str, payload: dict, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.stockrooms, item_id, "Stock room")
    return await repos.stockrooms.update(item_id, payload)


@router.get("/purchase-orders")
async def list_purchase_orders(status: str | None = None, vendor_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.purchase_orders.list(query_spec(filters={"status": status, "vendor_id": vendor_id, "active": True}, page=page, page_size=page_size, sort="-created_at"))


@router.post("/purchase-orders", status_code=201)
async def create_purchase_order(payload: PurchaseOrderIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    total = sum(float(line.get("quantity", 1)) * float(line.get("unit_cost", 0)) for line in payload.lines)
    order = PurchaseOrder(**payload.model_dump(), number=await next_number(repos.purchase_orders, "PO"), total_cost=total)
    return await repos.purchase_orders.create(order.model_dump(mode="json"))


@router.patch("/purchase-orders/{order_id}")
async def patch_purchase_order(order_id: str, payload: dict, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.purchase_orders, order_id, "Purchase order")
    if "lines" in payload:
        payload["total_cost"] = sum(float(line.get("quantity", 1)) * float(line.get("unit_cost", 0)) for line in payload["lines"])
    return await repos.purchase_orders.update(order_id, payload)


@router.post("/purchase-orders/{order_id}/order")
async def submit_purchase_order(order_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.purchase_orders, order_id, "Purchase order")
    return await patch_record(repos.purchase_orders, repos, order_id, {"status": "ordered", "ordered_at": utcnow()}, "purchase_order", user["id"], "order")


@router.post("/purchase-orders/{order_id}/receive")
async def receive_purchase_order(order_id: str, payload: dict, repos=Depends(get_repos), user=Depends(agent_roles)):
    order = await get_or_404(repos.purchase_orders, order_id, "Purchase order")
    stockroom_id = payload.get("stockroom_id")
    if stockroom_id:
        await get_or_404(repos.stockrooms, stockroom_id, "Stock room")
    created_assets = []
    for line in order.get("lines", []):
        for _ in range(int(line.get("quantity", 1))):
            asset = Asset(
                name=line.get("name", "Purchased asset"),
                asset_type=line.get("asset_type", "hardware"),
                vendor_id=order.get("vendor_id"),
                cost=line.get("unit_cost"),
                purchased_at=datetime.now(timezone.utc),
                stockroom_id=stockroom_id,
                purchase_order_id=order_id,
                status="in_stock",
            )
            created_assets.append(await repos.assets.create(asset.model_dump(mode="json")))
    updated = await patch_record(repos.purchase_orders, repos, order_id, {"status": "received", "received_at": utcnow()}, "purchase_order", user["id"], "receive")
    return {**updated, "created_asset_ids": [a["id"] for a in created_assets]}


@router.get("/transfer-orders")
async def list_transfer_orders(status: str | None = None, asset_id: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.transfer_orders.list(query_spec(filters={"status": status, "asset_id": asset_id, "active": True}, page_size=200, sort="-created_at"))


@router.post("/transfer-orders", status_code=201)
async def create_transfer_order(payload: TransferOrderIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.assets, payload.asset_id, "Asset")
    order = TransferOrder(**payload.model_dump(), number=await next_number(repos.transfer_orders, "TO"))
    return await repos.transfer_orders.create(order.model_dump(mode="json"))


@router.patch("/transfer-orders/{order_id}")
async def patch_transfer_order(order_id: str, payload: dict, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.transfer_orders, order_id, "Transfer order")
    return await repos.transfer_orders.update(order_id, payload)


@router.post("/transfer-orders/{order_id}/ship")
async def ship_transfer_order(order_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    order = await get_or_404(repos.transfer_orders, order_id, "Transfer order")
    if order.get("status") != "draft":
        raise HTTPException(400, "Only draft transfer orders can be shipped")
    await repos.assets.update(order["asset_id"], {"status": "in_transit"})
    return await patch_record(repos.transfer_orders, repos, order_id, {"status": "in_transit", "shipped_at": utcnow()}, "transfer_order", user["id"], "ship")


@router.post("/transfer-orders/{order_id}/receive")
async def receive_transfer_order(order_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    order = await get_or_404(repos.transfer_orders, order_id, "Transfer order")
    if order.get("status") != "in_transit":
        raise HTTPException(400, "Only in-transit transfer orders can be received")
    await repos.assets.update(order["asset_id"], {"status": "in_stock", "stockroom_id": order.get("to_stockroom_id")})
    return await patch_record(repos.transfer_orders, repos, order_id, {"status": "received", "received_at": utcnow()}, "transfer_order", user["id"], "receive")


@router.post("/assets/{asset_id}/dispose")
async def dispose_asset(asset_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.assets, asset_id, "Asset")
    return await patch_record(repos.assets, repos, asset_id, {"status": "disposed", "disposed_at": utcnow()}, "asset", user["id"], "dispose")


@router.get("/software-entitlements")
async def list_entitlements(vendor_id: str | None = None, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.software_entitlements.list(query_spec(filters={"vendor_id": vendor_id, "active": True}, page_size=200))


@router.post("/software-entitlements", status_code=201)
async def create_entitlement(payload: SoftwareEntitlementIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.software_entitlements.create(SoftwareEntitlement(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/software-entitlements/{item_id}")
async def patch_entitlement(item_id: str, payload: dict, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.software_entitlements, item_id, "Software entitlement")
    return await repos.software_entitlements.update(item_id, payload)


@router.post("/software-entitlements/{item_id}/reconcile")
async def reconcile_entitlement(item_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    entitlement = await get_or_404(repos.software_entitlements, item_id, "Software entitlement")
    product = (entitlement.get("product") or entitlement.get("name") or "").lower()
    allocated = 0
    for asset in (await repos.assets.list(query_spec(filters={"active": True}, page_size=200))).items:
        if asset.get("status") == "disposed":
            continue
        haystack = " ".join(str(v) for v in [asset.get("name"), asset.get("asset_type"), *(asset.get("attributes") or {}).values()]).lower()
        if product and product in haystack:
            allocated += 1
    purchased = int(entitlement.get("licenses_purchased", 0))
    compliant = allocated <= purchased
    updated = await repos.software_entitlements.update(item_id, {"licenses_allocated": allocated})
    return {**updated, "compliant": compliant, "shortfall": max(0, allocated - purchased)}


# ---- SLA recalculation and breach escalation ----


@router.post("/sla/recalculate/{record_type}/{record_id}")
async def recalculate_sla(record_type: str, record_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    repo = {"incident": repos.incidents, "request": repos.requests, "change": repos.changes}.get(record_type)
    if repo is None:
        raise HTTPException(400, "record_type must be incident, request, or change")
    record = await get_or_404(repo, record_id, record_type)
    instances = await create_sla_instances(repos, record_type, record.get("priority"), record)
    instances = refresh_sla_instances({**record, "sla_instances": instances})
    return await repo.update(record_id, {"sla_instances": instances})


@router.post("/sla/escalate-breaches")
async def escalate_breached_slas(repos=Depends(get_repos), user=Depends(admin_roles)):
    from app.services.jobs import escalate_sla_breaches
    return await escalate_sla_breaches(repos)


@router.post("/contracts/renewal-check")
async def contract_renewal_check(days: int = 60, repos=Depends(get_repos), user=Depends(admin_roles)):
    from app.services.jobs import notify_contract_renewals
    return await notify_contract_renewals(repos, days)
