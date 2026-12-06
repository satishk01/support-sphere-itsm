from datetime import datetime, timedelta, timezone
from typing import Any

from app.domain.enums import ApprovalState
from app.domain.models import Approval, WorkflowFlowRun
from app.domain.query import query_spec
from app.services.workflow import conditions_match, execute_workflow_action, notify_approvers, workflow_record_repo

MAX_FLOW_STEPS = 50


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def node_map(flow: dict) -> dict[str, dict]:
    return {node.get("id"): node for node in flow.get("nodes") or [] if node.get("id")}


def outgoing_edges(flow: dict, node_id: str) -> list[dict]:
    edges = [edge for edge in flow.get("edges") or [] if edge.get("from") == node_id]
    return sorted(edges, key=lambda edge: edge.get("order", 100))


def choose_edge(flow: dict, node_id: str, record: dict, context: dict, outcome: str | None = None) -> dict | None:
    edges = outgoing_edges(flow, node_id)
    if outcome:
        for edge in edges:
            if edge.get("kind") in {outcome, f"on_{outcome}"}:
                return edge
    for edge in edges:
        if edge.get("conditions") and conditions_match({**record, "context": context}, edge["conditions"]):
            return edge
    return next((edge for edge in edges if edge.get("kind") in {"else", "default"} or not edge.get("conditions") and not edge.get("kind")), None)


async def create_run(repos, flow: dict, record_type: str, record: dict, actor_id: str | None = None) -> dict:
    run = WorkflowFlowRun(flow_id=flow["id"], record_type=record_type, record_id=record["id"], actor_id=actor_id, current_node_id=flow.get("entry_node_id"))
    created = await repos.workflow_flow_runs.create(run.model_dump(mode="json"))
    return await resume_flow_run(repos, created["id"])


async def record_for_run(repos, run: dict) -> dict | None:
    repo = workflow_record_repo(repos, run["record_type"])
    return await repo.get(run["record_id"]) if repo else None


async def approval_outcome(repos, run: dict) -> str | None:
    approvals = await repos.approvals.list(query_spec(filters={"workflow_run_id": run["id"], "active": True}, page_size=100, sort="created_at"))
    if not approvals.items:
        return None
    if any(item.get("state") == ApprovalState.REQUESTED.value for item in approvals.items):
        return "waiting"
    if any(item.get("state") == ApprovalState.REJECTED.value for item in approvals.items):
        return "rejected"
    return "approved"


async def resume_flow_run(repos, run_id: str) -> dict | None:
    run = await repos.workflow_flow_runs.get(run_id)
    if not run or run.get("status") in {"completed", "failed", "cancelled"}:
        return run
    flow = await repos.workflow_flows.get(run["flow_id"])
    record = await record_for_run(repos, run)
    if not flow or not record or not flow.get("active", True):
        return await repos.workflow_flow_runs.update(run_id, {"status": "failed", "error": "Flow or target record is no longer available"})
    if not run.get("current_node_id"):
        run["current_node_id"] = flow.get("entry_node_id")

    nodes = node_map(flow)
    context = dict(run.get("context") or {})
    completed_nodes = list(run.get("completed_nodes") or [])
    status = "running"
    wait_type = None
    waiting_until = run.get("waiting_until")
    error = None

    try:
        for _ in range(MAX_FLOW_STEPS):
            if run.get("wait_type") == "timer":
                due = waiting_until and datetime.fromisoformat(str(waiting_until).replace("Z", "+00:00"))
                if due and due > now_utc():
                    status = "waiting"
                    wait_type = "timer"
                    break
                run["wait_type"] = None
                waiting_until = None
                edge = choose_edge(flow, run["current_node_id"], record, context)
                if not edge:
                    status = "completed"
                    break
                run["current_node_id"] = edge.get("to")
            if run.get("wait_type") == "approval":
                outcome = await approval_outcome(repos, run)
                if outcome == "waiting":
                    status = "waiting"
                    wait_type = "approval"
                    break
                run["wait_type"] = None
                edge = choose_edge(flow, run["current_node_id"], record, context, outcome or "approved")
                if not edge:
                    status = "completed"
                    break
                run["current_node_id"] = edge.get("to")
            node = nodes.get(run.get("current_node_id"))
            if not node:
                status = "completed" if run.get("current_node_id") else "failed"
                error = None if status == "completed" else f"Flow node '{run.get('current_node_id')}' was not found"
                break
            node_id = node["id"]
            node_type = node.get("type", "action")
            if node_type == "end":
                completed_nodes.append(node_id)
                status = "completed"
                break
            if node_type in {"condition", "decision", "branch"}:
                edge = choose_edge(flow, node_id, record, context)
                if not edge:
                    status = "completed"
                    break
                completed_nodes.append(node_id)
                run["current_node_id"] = edge.get("to")
                continue
            if node_type in {"timer", "wait"}:
                minutes = int(node.get("wait_minutes") or node.get("minutes") or 0)
                waiting_until = (now_utc() + timedelta(minutes=minutes)).isoformat()
                status = "waiting"
                wait_type = "timer"
                completed_nodes.append(node_id)
                break
            if node_type == "approval":
                existing = await repos.approvals.list(query_spec(filters={"workflow_run_id": run["id"], "state": "requested", "active": True}, page_size=1))
                if not existing.items:
                    approval = Approval(
                        record_type=run["record_type"],
                        record_id=run["record_id"],
                        stage=node.get("name") or "Workflow approval",
                        approver_id=node.get("approver_id"),
                        approver_group_id=node.get("approver_group_id"),
                        due_at=now_utc() + timedelta(minutes=int(node["due_minutes"])) if node.get("due_minutes") else None,
                        workflow_run_id=run["id"],
                    )
                    created = await repos.approvals.create(approval.model_dump(mode="json"))
                    await notify_approvers(repos, created)
                status = "waiting"
                wait_type = "approval"
                completed_nodes.append(node_id)
                break
            if node_type == "subflow":
                subflow = await repos.workflow_flows.get(node.get("flow_id", ""))
                if subflow and subflow.get("active", True):
                    child = await create_run(repos, subflow, run["record_type"], record, run.get("actor_id"))
                    context.setdefault("subflow_runs", []).append(child.get("id") if child else None)
                edge = choose_edge(flow, node_id, record, context)
                if not edge:
                    status = "completed"
                    break
                completed_nodes.append(node_id)
                run["current_node_id"] = edge.get("to")
                continue

            actions = node.get("actions") or ([node.get("action")] if node.get("action") else [])
            for action in actions:
                await execute_workflow_action(repos, {"record_type": run["record_type"], "name": node.get("name", node_id)}, action, record, run.get("actor_id"))
            edge = choose_edge(flow, node_id, record, context)
            if not edge:
                status = "completed"
                break
            completed_nodes.append(node_id)
            run["current_node_id"] = edge.get("to")
        else:
            status = "failed"
            error = "Flow exceeded the maximum step count"
    except Exception as exc:
        status = "failed"
        error = str(exc)[:2000]

    return await repos.workflow_flow_runs.update(
        run_id,
        {
            "current_node_id": run.get("current_node_id"),
            "status": status,
            "wait_type": wait_type,
            "waiting_until": waiting_until,
            "context": context,
            "completed_nodes": list(dict.fromkeys(completed_nodes)),
            "error": error,
        },
    )


async def resume_due_flow_runs(repos) -> dict:
    waiting = await repos.workflow_flow_runs.list(query_spec(filters={"status": "waiting"}, page_size=200, sort="waiting_until"))
    resumed = 0
    for run in waiting.items:
        if run.get("wait_type") == "timer":
            due = run.get("waiting_until") and datetime.fromisoformat(str(run["waiting_until"]).replace("Z", "+00:00"))
            if due and due > now_utc():
                continue
        if run.get("wait_type") == "approval" and await approval_outcome(repos, run) == "waiting":
            continue
        await resume_flow_run(repos, run["id"])
        resumed += 1
    return {"resumed": resumed}


async def start_matching_flows(repos, record_type: str, trigger: str, record: dict, actor_id: str | None = None) -> int:
    flows = await repos.workflow_flows.list(query_spec(filters={"record_type": record_type, "active": True}, page_size=200, sort="created_at"))
    started = 0
    for flow in flows.items:
        if flow.get("trigger", "on_update") not in {"any", trigger}:
            continue
        if not conditions_match(record, flow.get("conditions")):
            continue
        await create_run(repos, flow, record_type, record, actor_id)
        started += 1
    return started
