from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import admin_roles, agent_roles, get_current_user, get_repos, manager_roles
from app.domain.enums import RequestStage
from app.domain.models import Approval, CatalogBundle, CatalogItem, CatalogPolicy, CatalogVariable, CatalogVariableSet, Incident, Problem, RequestedItem, ServiceRequest, WorkNote, WorkTask
from app.domain.query import query_spec
from app.services.workflow import apply_assignment_rules, audit, calculate_priority, conditions_match, create_sla_instances, next_number, notify

router = APIRouter(tags=["catalog-requests"])


class CatalogItemIn(BaseModel):
    name: str
    short_description: str
    description: str = ""
    category: str = "General"
    variable_schema: list[dict] = []
    variable_set_ids: list[str] = []
    fulfillment_group_id: str | None = None
    requires_approval: bool = False
    approver_id: str | None = None
    approver_group_id: str | None = None
    delivery_minutes: int | None = None
    item_type: str = "catalog_item"
    target_record_type: str | None = None
    version: int = 1
    price: float | None = None
    recurring: bool = False
    availability_conditions: dict = {}
    dependency_item_ids: list[str] = []
    recommendation_tags: list[str] = []


class CatalogItemPatch(BaseModel):
    name: str | None = None
    short_description: str | None = None
    description: str | None = None
    category: str | None = None
    variable_schema: list[dict] | None = None
    variable_set_ids: list[str] | None = None
    fulfillment_group_id: str | None = None
    requires_approval: bool | None = None
    approver_id: str | None = None
    approver_group_id: str | None = None
    delivery_minutes: int | None = None
    item_type: str | None = None
    target_record_type: str | None = None
    version: int | None = None
    price: float | None = None
    recurring: bool | None = None
    availability_conditions: dict | None = None
    dependency_item_ids: list[str] | None = None
    recommendation_tags: list[str] | None = None
    active: bool = True


class VariableSetIn(BaseModel):
    name: str
    description: str = ""
    variables: list[CatalogVariable] = []
    active: bool = True


class VariableSetPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    variables: list[CatalogVariable] | None = None
    active: bool | None = None


class CatalogPolicyIn(BaseModel):
    name: str
    catalog_item_id: str | None = None
    conditions: dict = {}
    actions: list[dict] = []
    order: int = 100
    active: bool = True


class CatalogPolicyPatch(BaseModel):
    name: str | None = None
    catalog_item_id: str | None = None
    conditions: dict | None = None
    actions: list[dict] | None = None
    order: int | None = None
    active: bool | None = None


class CatalogBundleIn(BaseModel):
    name: str
    description: str = ""
    item_ids: list[str] = []
    conditions: dict = {}
    active: bool = True


class CatalogBundlePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    item_ids: list[str] | None = None
    conditions: dict | None = None
    active: bool | None = None


class RequestCreate(BaseModel):
    catalog_item_id: str
    variables: dict = {}
    subject: str | None = None
    description: str = ""


class CartEntry(BaseModel):
    catalog_item_id: str
    variables: dict = {}


class CartCheckoutIn(BaseModel):
    items: list[CartEntry]
    subject: str | None = None
    description: str = ""


class BundleCheckoutIn(BaseModel):
    variables: dict[str, dict] = {}
    subject: str | None = None
    description: str = ""


class CatalogFormIn(BaseModel):
    variables: dict = {}


class RequestPatch(BaseModel):
    subject: str | None = None
    description: str | None = None
    state: RequestStage | None = None
    assignee_id: str | None = None
    assignment_group_id: str | None = None
    variables: dict | None = None


class NoteRequest(BaseModel):
    note: str


@router.get("/catalog")
async def list_catalog(page: int = 1, page_size: int = 50, sort: str | None = None, q: str | None = None, category: str | None = None, repos=Depends(get_repos), user=Depends(get_current_user)):
    result = await list_records(repos.catalog_items, user, {"category": category, "active": True}, page, page_size, sort, q, scope_end_users=False)
    result.items = [item for item in result.items if conditions_match(user, item.get("availability_conditions"))]
    result.total = len(result.items)
    return result


def validate_catalog_item(payload: dict):
    item_type = payload.get("item_type", "catalog_item")
    if item_type not in {"catalog_item", "record_producer"}:
        raise HTTPException(400, "Unsupported catalog item_type")
    if item_type == "record_producer" and payload.get("target_record_type") not in {"incident", "problem"}:
        raise HTTPException(400, "record_producer items require target_record_type incident or problem")


@router.post("/catalog", status_code=201)
async def create_catalog_item(payload: CatalogItemIn, repos=Depends(get_repos), admin=Depends(admin_roles)):
    validate_catalog_item(payload.model_dump())
    for variable_set_id in payload.variable_set_ids:
        await get_or_404(repos.catalog_variable_sets, variable_set_id, "Catalog variable set")
    obj = CatalogItem(**payload.model_dump())
    created = await repos.catalog_items.create(obj.model_dump(mode="json"))
    await audit(repos, "catalog_item", created["id"], admin["id"], "create", None, created)
    return created


@router.get("/catalog/{item_id}")
async def get_catalog_item(item_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = await get_or_404(repos.catalog_items, item_id, "Catalog item")
    if not conditions_match(user, item.get("availability_conditions")):
        raise HTTPException(403, "Catalog item is not available")
    return item


@router.patch("/catalog/{item_id}")
async def patch_catalog_item(item_id: str, payload: CatalogItemPatch, repos=Depends(get_repos), admin=Depends(admin_roles)):
    before = await get_or_404(repos.catalog_items, item_id, "Catalog item")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    validate_catalog_item({**before, **patch})
    for variable_set_id in payload.variable_set_ids or []:
        await get_or_404(repos.catalog_variable_sets, variable_set_id, "Catalog variable set")
    if patch:
        patch["version"] = int(before.get("version", 1)) + 1
    updated = await repos.catalog_items.update(item_id, patch)
    await audit(repos, "catalog_item", item_id, admin["id"], "update", before, updated)
    return updated


@router.delete("/catalog/{item_id}")
async def delete_catalog_item(item_id: str, repos=Depends(get_repos), admin=Depends(admin_roles)):
    before = await get_or_404(repos.catalog_items, item_id, "Catalog item")
    updated = await repos.catalog_items.update(item_id, {"active": False})
    await audit(repos, "catalog_item", item_id, admin["id"], "retire", before, updated)
    return {"ok": True}


@router.get("/catalog-variable-sets")
async def list_variable_sets(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.catalog_variable_sets.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="name"))


@router.post("/catalog-variable-sets", status_code=201)
async def create_variable_set(payload: VariableSetIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    return await repos.catalog_variable_sets.create(CatalogVariableSet(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/catalog-variable-sets/{set_id}")
async def patch_variable_set(set_id: str, payload: VariableSetPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.catalog_variable_sets, set_id, "Catalog variable set")
    return await patch_record(repos.catalog_variable_sets, repos, set_id, payload.model_dump(exclude_unset=True, mode="json"), "catalog_variable_set", user["id"])


@router.delete("/catalog-variable-sets/{set_id}")
async def delete_variable_set(set_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.catalog_variable_sets, set_id, "Catalog variable set")
    return await patch_record(repos.catalog_variable_sets, repos, set_id, {"active": False}, "catalog_variable_set", user["id"], "retire")


@router.get("/catalog-policies")
async def list_catalog_policies(catalog_item_id: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.catalog_policies.list(query_spec(filters={"catalog_item_id": catalog_item_id, "active": True}, page=page, page_size=page_size, sort="order,created_at"))


@router.post("/catalog-policies", status_code=201)
async def create_catalog_policy(payload: CatalogPolicyIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    if payload.catalog_item_id:
        await get_or_404(repos.catalog_items, payload.catalog_item_id, "Catalog item")
    return await repos.catalog_policies.create(CatalogPolicy(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/catalog-policies/{policy_id}")
async def patch_catalog_policy(policy_id: str, payload: CatalogPolicyPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.catalog_policies, policy_id, "Catalog policy")
    if payload.catalog_item_id:
        await get_or_404(repos.catalog_items, payload.catalog_item_id, "Catalog item")
    return await patch_record(repos.catalog_policies, repos, policy_id, payload.model_dump(exclude_unset=True, mode="json"), "catalog_policy", user["id"])


@router.delete("/catalog-policies/{policy_id}")
async def delete_catalog_policy(policy_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.catalog_policies, policy_id, "Catalog policy")
    return await patch_record(repos.catalog_policies, repos, policy_id, {"active": False}, "catalog_policy", user["id"], "retire")


@router.get("/catalog-bundles")
async def list_catalog_bundles(page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(get_current_user)):
    result = await repos.catalog_bundles.list(query_spec(filters={"active": True}, page=page, page_size=page_size, sort="name"))
    result.items = [item for item in result.items if conditions_match(user, item.get("conditions"))]
    result.total = len(result.items)
    return result


@router.post("/catalog-bundles", status_code=201)
async def create_catalog_bundle(payload: CatalogBundleIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    for item_id in payload.item_ids:
        await get_or_404(repos.catalog_items, item_id, "Catalog item")
    return await repos.catalog_bundles.create(CatalogBundle(**payload.model_dump()).model_dump(mode="json"))


@router.post("/catalog-bundles/{bundle_id}/checkout", status_code=201)
async def checkout_catalog_bundle(bundle_id: str, payload: BundleCheckoutIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    bundle = await get_or_404(repos.catalog_bundles, bundle_id, "Catalog bundle")
    if not bundle.get("active", True) or not conditions_match(user, bundle.get("conditions")):
        raise HTTPException(403, "Catalog bundle is not available")
    entries = [CartEntry(catalog_item_id=item_id, variables=payload.variables.get(item_id, {})) for item_id in bundle.get("item_ids") or []]
    return await checkout_cart(repos, entries, user, payload.subject or bundle["name"], payload.description, bundle_id)


@router.patch("/catalog-bundles/{bundle_id}")
async def patch_catalog_bundle(bundle_id: str, payload: CatalogBundlePatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.catalog_bundles, bundle_id, "Catalog bundle")
    for item_id in payload.item_ids or []:
        await get_or_404(repos.catalog_items, item_id, "Catalog item")
    return await patch_record(repos.catalog_bundles, repos, bundle_id, payload.model_dump(exclude_unset=True, mode="json"), "catalog_bundle", user["id"])


@router.delete("/catalog-bundles/{bundle_id}")
async def delete_catalog_bundle(bundle_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.catalog_bundles, bundle_id, "Catalog bundle")
    return await patch_record(repos.catalog_bundles, repos, bundle_id, {"active": False}, "catalog_bundle", user["id"], "retire")


async def catalog_variables(repos, item: dict) -> list[dict]:
    variables = [dict(variable) for variable in item.get("variable_schema") or []]
    for variable_set_id in item.get("variable_set_ids") or []:
        variable_set = await repos.catalog_variable_sets.get(variable_set_id)
        if variable_set and variable_set.get("active", True):
            variables.extend(dict(variable) for variable in variable_set.get("variables") or [])
    deduped = {}
    for variable in variables:
        if variable.get("name"):
            deduped[variable["name"]] = variable
    return list(deduped.values())


async def evaluate_catalog_form(repos, item: dict, values: dict, user: dict) -> dict:
    variables = await catalog_variables(repos, item)
    policies = await repos.catalog_policies.list(query_spec(filters={"active": True}, page_size=200, sort="order,created_at"))
    resolved = dict(values)
    for policy in policies.items:
        if policy.get("catalog_item_id") and policy["catalog_item_id"] != item["id"]:
            continue
        context = {**user, **resolved, "variables": resolved}
        if not conditions_match(context, policy.get("conditions")):
            continue
        for action in policy.get("actions") or []:
            field = action.get("field")
            variable = next((entry for entry in variables if entry.get("name") == field), None)
            if not variable:
                continue
            action_type = action.get("type")
            if action_type == "hide":
                variable["hidden"] = True
            elif action_type == "show":
                variable["hidden"] = False
            elif action_type == "require":
                variable["required"] = True
            elif action_type == "optional":
                variable["required"] = False
            elif action_type == "set_value":
                resolved[field] = action.get("value")
                variable["value"] = action.get("value")
    return {"variables": variables, "values": resolved}


@router.post("/catalog/{item_id}/form")
async def resolve_catalog_form(item_id: str, payload: CatalogFormIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = await get_or_404(repos.catalog_items, item_id, "Catalog item")
    if not conditions_match(user, item.get("availability_conditions")):
        raise HTTPException(403, "Catalog item is not available")
    return await evaluate_catalog_form(repos, item, payload.variables, user)


@router.get("/catalog/{item_id}/recommendations")
async def catalog_recommendations(item_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = await get_or_404(repos.catalog_items, item_id, "Catalog item")
    candidates = await repos.catalog_items.list(query_spec(filters={"active": True}, page_size=200))
    tags = set(item.get("recommendation_tags") or [])
    recommendations = [
        candidate for candidate in candidates.items
        if candidate["id"] != item_id
        and conditions_match(user, candidate.get("availability_conditions"))
        and (candidate.get("category") == item.get("category") or tags.intersection(candidate.get("recommendation_tags") or []))
    ]
    return {"items": recommendations[:10]}


async def visible_request(repos, item_id: str, user: dict):
    item = await get_or_404(repos.requests, item_id, "Request")
    roles = set(user.get("roles", []))
    if not roles.intersection({"agent", "manager", "admin"}) and item.get("requester_id") != user["id"]:
        raise HTTPException(403, "You can only access your own requests")
    return item


@router.get("/requests")
async def list_requests(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, state: str | None = None, assignee_id: str | None = None, repos=Depends(get_repos), user=Depends(get_current_user)):
    return await list_records(repos.requests, user, {"state": state, "assignee_id": assignee_id, "active": True}, page, page_size, sort, q)


def validate_catalog_variables(variables: list[dict], values: dict):
    for variable in variables:
        if variable.get("hidden"):
            continue
        name = variable.get("name")
        label = variable.get("label") or name
        value = values.get(name)
        missing = value is None or (isinstance(value, str) and not value.strip())
        if variable.get("required") and missing:
            raise HTTPException(400, f"Required field '{label}' is missing")
        options = variable.get("options") or []
        if not missing and variable.get("type") == "select" and options and value not in options:
            raise HTTPException(400, f"Invalid value for '{label}'")


async def assert_catalog_dependencies(repos, item: dict, user: dict):
    missing = []
    for dependency_id in item.get("dependency_item_ids") or []:
        ordered = await repos.requested_items.list(query_spec(filters={"catalog_item_id": dependency_id, "requester_id": user["id"], "active": True}, page_size=1))
        if not ordered.items:
            dependency = await repos.catalog_items.get(dependency_id)
            missing.append((dependency or {}).get("name", dependency_id))
    if missing:
        raise HTTPException(400, f"Dependent catalog items must be requested first: {', '.join(missing)}")


async def create_produced_record(repos, item: dict, values: dict, user: dict) -> dict:
    target = item.get("target_record_type")
    subject = values.get("subject") or item["name"]
    description = values.get("description") or item.get("description") or item.get("short_description", "")
    if target == "incident":
        impact = values.get("impact", "medium")
        urgency = values.get("urgency", "medium")
        record = Incident(
            subject=subject,
            description=description,
            number=await next_number(repos.incidents, "INC"),
            requester_id=user["id"],
            category=values.get("category"),
            impact=impact,
            urgency=urgency,
            priority=calculate_priority(impact, urgency),
            ci_id=values.get("ci_id"),
            service_id=values.get("service_id"),
        )
        data = record.model_dump(mode="json")
        await apply_assignment_rules(repos, "incident", data)
        data["sla_instances"] = await create_sla_instances(repos, "incident", data["priority"], data)
        created = await repos.incidents.create(data)
        await audit(repos, "incident", created["id"], user["id"], "record_producer_create", None, created)
        return {"record_type": "incident", "record": created}
    if target == "problem":
        record = Problem(subject=subject, description=description, number=await next_number(repos.problems, "PRB"), requester_id=user["id"], category=values.get("category"), priority=values.get("priority", "3"))
        created = await repos.problems.create(record.model_dump(mode="json"))
        await audit(repos, "problem", created["id"], user["id"], "record_producer_create", None, created)
        return {"record_type": "problem", "record": created}
    raise HTTPException(400, "Unsupported record producer target")


async def create_item_fulfillment(repos, request: dict, item: dict, values: dict, subject: str, user: dict) -> dict:
    requested_item = RequestedItem(
        subject=subject,
        description=item.get("description") or item.get("short_description", ""),
        catalog_item_id=item["id"],
        variables=values,
        request_id=request["id"],
        number=await next_number(repos.requested_items, "RITM"),
        requester_id=user["id"],
        assignment_group_id=item.get("fulfillment_group_id"),
        priority=request.get("priority", "3"),
        state=RequestStage.APPROVAL if item.get("requires_approval") else RequestStage.FULFILLMENT,
    )
    item_record = await repos.requested_items.create(requested_item.model_dump(mode="json"))
    await audit(repos, "requested_item", item_record["id"], user["id"], "create", None, item_record)
    task = WorkTask(
        parent_type="requested_item",
        parent_id=item_record["id"],
        subject=f"Fulfill {item['name']}",
        description=item.get("short_description", ""),
        assignment_group_id=item.get("fulfillment_group_id"),
        priority=request.get("priority", "3"),
        due_at=datetime.now(timezone.utc) + timedelta(minutes=item["delivery_minutes"]) if item.get("delivery_minutes") else None,
    )
    await repos.tasks.create(task.model_dump(mode="json"))
    if item.get("requires_approval") and (item.get("approver_id") or item.get("approver_group_id")):
        approval = Approval(record_type="requested_item", record_id=item_record["id"], approver_id=item.get("approver_id"), approver_group_id=item.get("approver_group_id"))
        created_approval = await repos.approvals.create(approval.model_dump(mode="json"))
        approver_ids = [created_approval["approver_id"]] if created_approval.get("approver_id") else []
        if created_approval.get("approver_group_id"):
            group = await repos.groups.get(created_approval["approver_group_id"])
            approver_ids.extend((group or {}).get("member_ids", []))
        for approver_id in dict.fromkeys(filter(None, approver_ids)):
            await notify(repos, approver_id, f"Approval requested for {item_record['number']}: {item_record['subject']}", "requested_item", item_record["id"])
    return item_record


@router.post("/requests", status_code=201)
async def submit_request(payload: RequestCreate, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = await get_or_404(repos.catalog_items, payload.catalog_item_id, "Catalog item")
    if not item.get("active", True):
        raise HTTPException(400, "Catalog item is inactive")
    if not conditions_match(user, item.get("availability_conditions")):
        raise HTTPException(403, "Catalog item is not available")
    await assert_catalog_dependencies(repos, item, user)
    form = await evaluate_catalog_form(repos, item, payload.variables, user)
    values = form["values"]
    validate_catalog_variables(form["variables"], values)
    if item.get("item_type") == "record_producer":
        return await create_produced_record(repos, item, values, user)
    payload.variables = values
    subject = payload.subject or item["name"]
    obj = ServiceRequest(
        subject=subject,
        description=payload.description or item.get("short_description", ""),
        state=RequestStage.APPROVAL if item.get("requires_approval") else RequestStage.SUBMITTED,
        catalog_item_id=payload.catalog_item_id,
        variables=payload.variables,
        number=await next_number(repos.requests, "REQ"),
        requester_id=user["id"],
        assignment_group_id=item.get("fulfillment_group_id"),
        priority="3",
    )
    data = obj.model_dump(mode="json")
    await apply_assignment_rules(repos, "request", data)
    data["sla_instances"] = await create_sla_instances(repos, "request", data["priority"], data)
    created = await repos.requests.create(data)
    await audit(repos, "request", created["id"], user["id"], "create", None, created)

    item_record = await create_item_fulfillment(repos, created, item, payload.variables, subject, user)
    created["items"] = [item_record]
    created["total_price"] = item.get("price") or 0
    return created


async def checkout_cart(repos, entries: list[CartEntry], user: dict, subject: str | None = None, description: str = "", bundle_id: str | None = None) -> dict:
    if not entries:
        raise HTTPException(400, "At least one catalog item is required")
    prepared = []
    for entry in entries:
        item = await get_or_404(repos.catalog_items, entry.catalog_item_id, "Catalog item")
        if not item.get("active", True) or not conditions_match(user, item.get("availability_conditions")):
            raise HTTPException(403, f"Catalog item '{item.get('name')}' is not available")
        if item.get("item_type") == "record_producer":
            raise HTTPException(400, f"Record producer '{item.get('name')}' must be submitted individually")
        await assert_catalog_dependencies(repos, item, user)
        form = await evaluate_catalog_form(repos, item, entry.variables, user)
        validate_catalog_variables(form["variables"], form["values"])
        prepared.append((item, form["values"]))

    requires_approval = any(item.get("requires_approval") for item, _ in prepared)
    request = ServiceRequest(
        subject=subject or "Cart checkout",
        description=description or "Multi-item catalog request",
        state=RequestStage.APPROVAL if requires_approval else RequestStage.SUBMITTED,
        catalog_item_id=prepared[0][0]["id"],
        item_ids=[item["id"] for item, _ in prepared],
        bundle_id=bundle_id,
        variables={item["id"]: values for item, values in prepared},
        number=await next_number(repos.requests, "REQ"),
        requester_id=user["id"],
        priority="3",
    )
    data = request.model_dump(mode="json")
    await apply_assignment_rules(repos, "request", data)
    data["sla_instances"] = await create_sla_instances(repos, "request", data["priority"], data)
    created = await repos.requests.create(data)
    await audit(repos, "request", created["id"], user["id"], "cart_checkout", None, created)
    requested_items = [await create_item_fulfillment(repos, created, item, values, item["name"], user) for item, values in prepared]
    created["items"] = requested_items
    created["total_price"] = sum(float(item.get("price") or 0) for item, _ in prepared)
    return created


@router.post("/requests/cart", status_code=201)
async def submit_cart(payload: CartCheckoutIn, repos=Depends(get_repos), user=Depends(get_current_user)):
    return await checkout_cart(repos, payload.items, user, payload.subject, payload.description)


async def visible_requested_item(repos, item_id: str, user: dict):
    item = await get_or_404(repos.requested_items, item_id, "Requested item")
    roles = set(user.get("roles", []))
    if not roles.intersection({"agent", "manager", "admin"}) and item.get("requester_id") != user["id"]:
        raise HTTPException(403, "You can only access your own requested items")
    return item


@router.get("/requested-items")
async def list_requested_items(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, state: str | None = None, request_id: str | None = None, repos=Depends(get_repos), user=Depends(get_current_user)):
    return await list_records(repos.requested_items, user, {"state": state, "request_id": request_id, "active": True}, page, page_size, sort, q)


class RequestedItemPatch(BaseModel):
    state: RequestStage | None = None
    assignee_id: str | None = None
    assignment_group_id: str | None = None
    priority: str | None = None


async def sync_parent_request_state(repos, request_id: str, actor_id: str):
    request = await repos.requests.get(request_id)
    if not request:
        return None
    items = await repos.requested_items.list(query_spec(filters={"request_id": request_id, "active": True}, page_size=200))
    states = {x.get("state") for x in items.items}
    if states and states.issubset({"completed"}):
        target = RequestStage.COMPLETED.value
    elif "rejected" in states:
        target = RequestStage.REJECTED.value
    elif "cancelled" in states:
        target = RequestStage.CANCELLED.value
    elif "approval" in states:
        target = RequestStage.APPROVAL.value
    elif "fulfillment" in states or "submitted" in states:
        target = RequestStage.FULFILLMENT.value
    else:
        return request
    if request.get("state") != target:
        return await patch_record(repos.requests, repos, request_id, {"state": target}, "request", actor_id, "request_sync")
    return request


@router.get("/requested-items/{item_id}")
async def get_requested_item(item_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    item = await visible_requested_item(repos, item_id, user)
    tasks = await repos.tasks.list(query_spec(filters={"parent_type": "requested_item", "parent_id": item_id, "active": True}, page_size=100, sort="order,created_at"))
    approvals = await repos.approvals.list(query_spec(filters={"record_type": "requested_item", "record_id": item_id, "active": True}, page_size=100))
    return {**item, "tasks": tasks.items, "approval_records": approvals.items}


@router.patch("/requested-items/{item_id}")
async def patch_requested_item(item_id: str, payload: RequestedItemPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.requested_items, item_id, "Requested item")
    updated = await patch_record(repos.requested_items, repos, item_id, payload.model_dump(exclude_unset=True, mode="json"), "requested_item", user["id"])
    await sync_parent_request_state(repos, before["request_id"], user["id"])
    return updated


@router.get("/requests/{request_id}")
async def get_request(request_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    request = await visible_request(repos, request_id, user)
    items = await repos.requested_items.list(query_spec(filters={"request_id": request_id, "active": True}, page_size=100))
    return {**request, "items": items.items}


@router.patch("/requests/{request_id}")
async def patch_request(request_id: str, payload: RequestPatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.requests, request_id, "Request")
    return await patch_record(repos.requests, repos, request_id, payload.model_dump(exclude_unset=True, mode="json"), "request", user["id"])


@router.post("/requests/{request_id}/approve")
async def approve_request(request_id: str, repos=Depends(get_repos), user=Depends(manager_roles)):
    before = await get_or_404(repos.requests, request_id, "Request")
    approvals = list(before.get("approvals", []))
    approvals.append({"actor_id": user["id"], "decision": "approved"})
    patch = {"state": RequestStage.FULFILLMENT.value, "approvals": approvals}
    return await patch_record(repos.requests, repos, request_id, patch, "request", user["id"], "approve")


@router.post("/requests/{request_id}/reject")
async def reject_request(request_id: str, repos=Depends(get_repos), user=Depends(manager_roles)):
    before = await get_or_404(repos.requests, request_id, "Request")
    approvals = list(before.get("approvals", []))
    approvals.append({"actor_id": user["id"], "decision": "rejected"})
    patch = {"state": RequestStage.REJECTED.value, "approvals": approvals}
    return await patch_record(repos.requests, repos, request_id, patch, "request", user["id"], "reject")


@router.post("/requests/{request_id}/advance")
async def advance_request(request_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.requests, request_id, "Request")
    order = [RequestStage.SUBMITTED, RequestStage.APPROVAL, RequestStage.FULFILLMENT, RequestStage.COMPLETED]
    current = before.get("state")
    if current not in order[:-1]:
        raise HTTPException(400, f"Request in state {current} cannot be advanced")
    target = order[order.index(current) + 1]
    return await patch_record(repos.requests, repos, request_id, {"state": target.value}, "request", user["id"], "advance")


@router.post("/requests/{request_id}/work-notes")
async def add_request_note(request_id: str, payload: NoteRequest, repos=Depends(get_repos), user=Depends(get_current_user)):
    before = await visible_request(repos, request_id, user)
    notes = list(before.get("work_notes", []))
    notes.append(WorkNote(author_id=user["id"], note=payload.note).model_dump(mode="json"))
    return await patch_record(repos.requests, repos, request_id, {"work_notes": notes}, "request", user["id"], "work_note")
