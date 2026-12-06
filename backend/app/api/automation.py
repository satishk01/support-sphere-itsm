from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.crud import get_or_404, patch_record
from app.api.deps import admin_roles, agent_roles, get_repos
from app.domain.models import ApprovalFlow, WorkflowFlow, WorkflowRule
from app.domain.query import query_spec
from app.services.flows import create_run, resume_flow_run
from app.services.workflow import conditions_match, workflow_record_repo

router = APIRouter(tags=["automation"])


class WorkflowRuleIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    record_type: str = "incident"
    trigger: str = "on_update"
    conditions: dict = {}
    actions: list[dict] = []
    order: int = 100
    active: bool = True


class WorkflowRulePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    record_type: str | None = None
    trigger: str | None = None
    conditions: dict | None = None
    actions: list[dict] | None = None
    order: int | None = None
    active: bool | None = None


class ApprovalFlowIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    record_type: str = "requested_item"
    conditions: dict = {}
    stages: list[dict] = []
    active: bool = True


class ApprovalFlowPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    record_type: str | None = None
    conditions: dict | None = None
    stages: list[dict] | None = None
    active: bool | None = None


class WorkflowFlowIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    record_type: str = "incident"
    trigger: str = "on_update"
    conditions: dict = {}
    entry_node_id: str
    nodes: list[dict] = []
    edges: list[dict] = []
    version: int = 1
    active: bool = True


class WorkflowFlowPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    record_type: str | None = None
    trigger: str | None = None
    conditions: dict | None = None
    entry_node_id: str | None = None
    nodes: list[dict] | None = None
    edges: list[dict] | None = None
    version: int | None = None
    active: bool | None = None


class FlowRunIn(BaseModel):
    record_id: str


def validate_flow(payload: WorkflowFlowIn | WorkflowFlowPatch, repos):
    if payload.record_type and not workflow_record_repo(repos, payload.record_type):
        raise HTTPException(400, "Unsupported workflow record_type")
    nodes = payload.nodes or []
    node_ids = [node.get("id") for node in nodes]
    if nodes and (len(node_ids) != len(set(node_ids)) or not all(node_ids)):
        raise HTTPException(400, "Flow nodes must have unique id values")
    if payload.entry_node_id and nodes and payload.entry_node_id not in node_ids:
        raise HTTPException(400, "entry_node_id must reference an existing node")


@router.get("/workflow-catalog")
async def workflow_catalog(user=Depends(agent_roles)):
    return {
        "record_types": ["incident", "request", "requested_item", "problem", "change", "task", "approval", "alert", "outage", "improvement", "release"],
        "triggers": ["on_create", "on_update", "on_state_change", "on_approval", "any"],
        "condition_operators": ["eq", "ne", "in", "not_in", "contains", "exists", "not_exists", "changed"],
        "action_types": ["set_fields", "create_task", "request_approval", "request_approval_flow", "notify", "add_activity", "emit_event", "start_flow"],
        "flow_node_types": ["action", "condition", "timer", "approval", "subflow", "end"],
    }


@router.get("/workflow-rules")
async def list_workflow_rules(record_type: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.workflow_rules.list(query_spec(filters={"record_type": record_type, "active": True}, page=page, page_size=page_size, sort="order,created_at"))


@router.post("/workflow-rules", status_code=201)
async def create_workflow_rule(payload: WorkflowRuleIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    if not workflow_record_repo(repos, payload.record_type):
        raise HTTPException(400, "Unsupported workflow record_type")
    return await repos.workflow_rules.create(WorkflowRule(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/workflow-rules/{rule_id}")
async def patch_workflow_rule(rule_id: str, payload: WorkflowRulePatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    before = await get_or_404(repos.workflow_rules, rule_id, "Workflow rule")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    if patch.get("record_type") and not workflow_record_repo(repos, patch["record_type"]):
        raise HTTPException(400, "Unsupported workflow record_type")
    return await patch_record(repos.workflow_rules, repos, rule_id, patch, "workflow_rule", user["id"])


@router.delete("/workflow-rules/{rule_id}")
async def delete_workflow_rule(rule_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    before = await get_or_404(repos.workflow_rules, rule_id, "Workflow rule")
    return await patch_record(repos.workflow_rules, repos, rule_id, {"active": False}, "workflow_rule", user["id"], "retire")


class RuleTestRequest(BaseModel):
    record_id: str


@router.post("/workflow-rules/{rule_id}/test")
async def test_workflow_rule(rule_id: str, payload: RuleTestRequest, repos=Depends(get_repos), user=Depends(agent_roles)):
    rule = await get_or_404(repos.workflow_rules, rule_id, "Workflow rule")
    repo = workflow_record_repo(repos, rule["record_type"])
    if not repo:
        raise HTTPException(400, "Unsupported workflow record_type")
    record = await get_or_404(repo, payload.record_id, "Record")
    return {
        "rule_id": rule_id,
        "record_id": payload.record_id,
        "conditions_match": conditions_match(record, rule.get("conditions")),
        "actions": [action.get("type", "unknown") for action in rule.get("actions", [])],
    }


@router.get("/workflow-executions")
async def list_workflow_executions(record_type: str | None = None, record_id: str | None = None, status: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.workflow_executions.list(query_spec(filters={"record_type": record_type, "record_id": record_id, "status": status}, page=page, page_size=page_size, sort="-created_at"))


@router.get("/workflow-flows")
async def list_workflow_flows(record_type: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.workflow_flows.list(query_spec(filters={"record_type": record_type, "active": True}, page=page, page_size=page_size, sort="name"))


@router.post("/workflow-flows", status_code=201)
async def create_workflow_flow(payload: WorkflowFlowIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    validate_flow(payload, repos)
    return await repos.workflow_flows.create(WorkflowFlow(**payload.model_dump()).model_dump(mode="json"))


@router.get("/workflow-flows/{flow_id}")
async def get_workflow_flow(flow_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.workflow_flows, flow_id, "Workflow flow")


@router.patch("/workflow-flows/{flow_id}")
async def patch_workflow_flow(flow_id: str, payload: WorkflowFlowPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    before = await get_or_404(repos.workflow_flows, flow_id, "Workflow flow")
    merged = {**before, **payload.model_dump(exclude_unset=True, mode="json")}
    validate_flow(WorkflowFlowIn(**merged), repos)
    return await patch_record(repos.workflow_flows, repos, flow_id, payload.model_dump(exclude_unset=True, mode="json"), "workflow_flow", user["id"])


@router.delete("/workflow-flows/{flow_id}")
async def delete_workflow_flow(flow_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.workflow_flows, flow_id, "Workflow flow")
    return await patch_record(repos.workflow_flows, repos, flow_id, {"active": False}, "workflow_flow", user["id"], "retire")


@router.post("/workflow-flows/{flow_id}/run")
async def run_workflow_flow(flow_id: str, payload: FlowRunIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    flow = await get_or_404(repos.workflow_flows, flow_id, "Workflow flow")
    repo = workflow_record_repo(repos, flow["record_type"])
    record = await get_or_404(repo, payload.record_id, "Record")
    return await create_run(repos, flow, flow["record_type"], record, user["id"])


@router.get("/workflow-flow-runs")
async def list_flow_runs(flow_id: str | None = None, record_id: str | None = None, status: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.workflow_flow_runs.list(query_spec(filters={"flow_id": flow_id, "record_id": record_id, "status": status}, page=page, page_size=page_size, sort="-created_at"))


@router.get("/workflow-flow-runs/{run_id}")
async def get_flow_run(run_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await get_or_404(repos.workflow_flow_runs, run_id, "Workflow flow run")


@router.post("/workflow-flow-runs/{run_id}/resume")
async def resume_run(run_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.workflow_flow_runs, run_id, "Workflow flow run")
    return await resume_flow_run(repos, run_id)


@router.post("/workflow-flow-runs/{run_id}/cancel")
async def cancel_run(run_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.workflow_flow_runs, run_id, "Workflow flow run")
    return await patch_record(repos.workflow_flow_runs, repos, run_id, {"status": "cancelled", "wait_type": None, "waiting_until": None}, "workflow_flow_run", user["id"], "cancel")


@router.get("/approval-flows")
async def list_approval_flows(record_type: str | None = None, page: int = 1, page_size: int = 50, repos=Depends(get_repos), user=Depends(agent_roles)):
    return await repos.approval_flows.list(query_spec(filters={"record_type": record_type, "active": True}, page=page, page_size=page_size, sort="created_at"))


@router.post("/approval-flows", status_code=201)
async def create_approval_flow(payload: ApprovalFlowIn, repos=Depends(get_repos), user=Depends(admin_roles)):
    if not payload.stages:
        raise HTTPException(400, "At least one approval stage is required")
    for index, stage in enumerate(payload.stages):
        if not stage.get("approver_id") and not stage.get("approver_group_id"):
            raise HTTPException(400, f"Stage {index + 1} requires approver_id or approver_group_id")
    return await repos.approval_flows.create(ApprovalFlow(**payload.model_dump()).model_dump(mode="json"))


@router.patch("/approval-flows/{flow_id}")
async def patch_approval_flow(flow_id: str, payload: ApprovalFlowPatch, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.approval_flows, flow_id, "Approval flow")
    patch = payload.model_dump(exclude_unset=True, mode="json")
    if patch.get("stages") is not None and not patch["stages"]:
        raise HTTPException(400, "At least one approval stage is required")
    return await patch_record(repos.approval_flows, repos, flow_id, patch, "approval_flow", user["id"])


@router.delete("/approval-flows/{flow_id}")
async def delete_approval_flow(flow_id: str, repos=Depends(get_repos), user=Depends(admin_roles)):
    await get_or_404(repos.approval_flows, flow_id, "Approval flow")
    return await patch_record(repos.approval_flows, repos, flow_id, {"active": False}, "approval_flow", user["id"], "retire")
