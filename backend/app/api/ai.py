import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.crud import get_or_404
from app.api.deps import agent_roles, get_current_user, get_repos
from app.ai.prompts.prompts import ANALYTICS_SYSTEM, ASSISTANT_SYSTEM, COPILOT_SYSTEM, DRAFT_SYSTEM, SUMMARY_SYSTEM, TRIAGE_SYSTEM
from app.domain.enums import Impact, Urgency
from app.domain.query import NULL_FILTER, query_spec
from app.services.copilot import TICKET_RE, build_insights, detect_intent, find_ticket_by_number, parse_analytics_spec, record_link, retrieve_context, summarize_report

router = APIRouter(prefix="/ai", tags=["ai"])


class TriageRequest(BaseModel):
    subject: str
    description: str = ""


class TriageResponse(BaseModel):
    category: str = "General"
    impact: Impact = Impact.MEDIUM
    urgency: Urgency = Urgency.MEDIUM
    assignment_group: str | None = None
    rationale: str = ""
    ai_generated: bool = True
    demo_mode: bool = False


class SummarizeRequest(BaseModel):
    record_type: str = "incident"
    record_id: str


class SummaryResponse(BaseModel):
    summary: str
    key_facts: list[str] = []
    next_action: str | None = None
    ai_generated: bool = True
    demo_mode: bool = False


class DraftRequest(BaseModel):
    record_type: str = "incident"
    record_id: str
    audience: str = "customer"


class DraftResponse(BaseModel):
    draft: str
    tone: str = "professional"
    ai_generated: bool = True
    demo_mode: bool = False


class AssistantRequest(BaseModel):
    message: str


class AssistantTicket(BaseModel):
    subject: str
    description: str
    category: str = "General"
    impact: Impact = Impact.MEDIUM
    urgency: Urgency = Urgency.MEDIUM


class AssistantResponse(BaseModel):
    answer: str
    resolved: bool = False
    articles: list[dict] = []
    suggested_ticket: AssistantTicket | None = None
    ai_generated: bool = True
    demo_mode: bool = False


class NLQueryRequest(BaseModel):
    text: str
    resource: str = "incidents"


class CopilotMessage(BaseModel):
    role: str = "user"
    content: str


class CopilotRequest(BaseModel):
    message: str = Field(min_length=1)
    history: list[CopilotMessage] = []
    context: dict[str, Any] = {}


class CopilotResponse(BaseModel):
    answer: str
    references: list[dict] = []
    suggested_actions: list[dict] = []
    follow_ups: list[str] = []
    data: dict | None = None
    suggested_ticket: AssistantTicket | None = None
    ai_generated: bool = True
    demo_mode: bool = False


class AnalyticsAskRequest(BaseModel):
    question: str = Field(min_length=3)


def heuristic_triage(subject: str, description: str) -> dict[str, Any]:
    text = f"{subject} {description}".lower()
    category = "General"
    group_hint = None
    if any(x in text for x in ["network", "wifi", "vpn", "internet", "lan"]):
        category, group_hint = "Network", "network"
    elif any(x in text for x in ["password", "login", "access", "permission", "account"]):
        category, group_hint = "Access", "identity"
    elif any(x in text for x in ["laptop", "printer", "hardware", "keyboard", "monitor"]):
        category, group_hint = "Hardware", "desktop"
    elif any(x in text for x in ["software", "install", "application", "outlook", "excel"]):
        category, group_hint = "Software", "application"
    high = any(x in text for x in ["outage", "down", "urgent", "cannot work", "security", "breach", "all users"])
    low = any(x in text for x in ["question", "minor", "cosmetic"])
    impact = "low" if low else ("high" if high else "medium")
    urgency = "high" if high or "asap" in text else ("low" if low else "medium")
    return {"category": category, "impact": impact, "urgency": urgency, "assignment_group": group_hint, "rationale": "Heuristic keyword triage"}


async def find_group(repos, hint: str | None):
    groups = (await repos.groups.list(query_spec(page_size=100))).items
    if hint:
        for group in groups:
            if hint.lower() in group.get("name", "").lower():
                return group["id"]
    return groups[0]["id"] if groups else None


async def safe_complete(request, system: str, prompt: str) -> tuple[dict, bool]:
    provider = request.app.state.ai_provider
    if provider.name == "mock":
        return {}, True
    try:
        return await provider.complete_json(system, prompt), False
    except Exception:
        return {}, True


@router.post("/triage", response_model=TriageResponse)
async def triage(payload: TriageRequest, request: Request, repos=Depends(get_repos), user=Depends(get_current_user)):
    heuristic = heuristic_triage(payload.subject, payload.description)
    prompt = f"Subject: {payload.subject}\nDescription: {payload.description}"
    data, demo = await safe_complete(request, TRIAGE_SYSTEM, prompt)
    merged = {**heuristic, **{k: v for k, v in data.items() if k in {"category", "impact", "urgency", "assignment_group", "rationale"}}}
    if merged.get("assignment_group") and len(str(merged["assignment_group"])) < 30:
        merged["assignment_group"] = await find_group(repos, str(merged["assignment_group"]))
    elif merged.get("assignment_group") in {"network", "identity", "desktop", "application", None}:
        merged["assignment_group"] = await find_group(repos, merged.get("assignment_group"))
    try:
        return TriageResponse(**merged, demo_mode=demo)
    except Exception:
        return TriageResponse(**heuristic, demo_mode=True)


def repo_for(repos, record_type: str):
    mapping = {"incident": repos.incidents, "request": repos.requests, "problem": repos.problems, "change": repos.changes}
    if record_type not in mapping:
        raise HTTPException(400, "record_type must be incident, request, problem, or change")
    return mapping[record_type]


@router.post("/summarize", response_model=SummaryResponse)
async def summarize(payload: SummarizeRequest, request: Request, repos=Depends(get_repos), user=Depends(agent_roles)):
    record = await get_or_404(repo_for(repos, payload.record_type), payload.record_id, "Record")
    notes = "\n".join(f"- {n.get('note')}" for n in record.get("work_notes", []))
    prompt = f"Subject: {record.get('subject')}\nDescription: {record.get('description')}\nState: {record.get('state')}\nWork notes:\n{notes}"
    data, demo = await safe_complete(request, SUMMARY_SYSTEM, prompt)
    if data.get("summary"):
        return SummaryResponse(**{k: data.get(k) for k in ["summary", "key_facts", "next_action"] if k in data}, demo_mode=demo)
    note_count = len(record.get("work_notes", []))
    summary = f"{record.get('number', '')}: {record.get('subject')} is currently {record.get('state')}. Priority {record.get('priority') or 'unset'}; {note_count} work note(s) recorded."
    return SummaryResponse(summary=summary, key_facts=[record.get("description", "")[:180]], next_action="Review assignment and update the ticket.", demo_mode=True)


def keyword_score(text: str, article: dict) -> int:
    words = {w for w in re.findall(r"[a-zA-Z]{4,}", text.lower())}
    haystack = f"{article.get('title', '')} {article.get('body', '')} {' '.join(article.get('tags', []))}".lower()
    return sum(1 for word in words if word in haystack)


@router.post("/suggest-kb")
async def suggest_kb(payload: TriageRequest, repos=Depends(get_repos), user=Depends(get_current_user)):
    articles = (await repos.kb_articles.list(query_spec(filters={"status": "published", "active": True}, page_size=100))).items
    text = f"{payload.subject} {payload.description}"
    scored = sorted(((keyword_score(text, a), a) for a in articles), key=lambda pair: pair[0], reverse=True)
    return {"items": [a for score, a in scored if score > 0][:5], "demo_mode": True, "ai_generated": True}


@router.post("/draft-reply", response_model=DraftResponse)
async def draft_reply(payload: DraftRequest, request: Request, repos=Depends(get_repos), user=Depends(agent_roles)):
    record = await get_or_404(repo_for(repos, payload.record_type), payload.record_id, "Record")
    prompt = f"Audience: {payload.audience}\nTicket: {record}"
    data, demo = await safe_complete(request, DRAFT_SYSTEM, prompt)
    if data.get("draft"):
        return DraftResponse(draft=data["draft"], tone=data.get("tone", "professional"), demo_mode=demo)
    draft = f"Hello,\n\nWe are actively working on '{record.get('subject')}'. Current status is {record.get('state')}. We will update you as soon as there is meaningful progress.\n\nKind regards,\nIT Service Desk"
    if record.get("state") in {"resolved", "closed"}:
        draft = f"Hello,\n\n'{record.get('subject')}' has been resolved. Resolution: {record.get('resolution_notes') or 'See ticket notes'}.\n\nKind regards,\nIT Service Desk"
    return DraftResponse(draft=draft, demo_mode=True)


@router.post("/similar-incidents")
async def similar_incidents(payload: TriageRequest, repos=Depends(get_repos), user=Depends(agent_roles)):
    incidents = (await repos.incidents.list(query_spec(filters={"active": True}, page_size=200))).items
    text = f"{payload.subject} {payload.description}"
    scored = sorted(((keyword_score(text, {"title": x.get("subject", ""), "body": x.get("description", ""), "tags": []}), x) for x in incidents), key=lambda pair: pair[0], reverse=True)
    items = [x for score, x in scored if score > 1][:8]
    return {"items": items, "problem_candidate": len(items) >= 3, "ai_generated": True, "demo_mode": True}


@router.post("/assistant", response_model=AssistantResponse)
async def assistant(payload: AssistantRequest, request: Request, repos=Depends(get_repos), user=Depends(get_current_user)):
    articles_result = await suggest_kb(TriageRequest(subject=payload.message), repos, user)
    articles = articles_result["items"][:3]
    prompt = f"User message: {payload.message}\nAvailable articles: {[{'id': a['id'], 'title': a['title']} for a in articles]}"
    data, demo = await safe_complete(request, ASSISTANT_SYSTEM, prompt)
    triage_data = heuristic_triage(payload.message, "")
    fallback_ticket = AssistantTicket(subject=payload.message[:90], description=payload.message, category=triage_data["category"], impact=triage_data["impact"], urgency=triage_data["urgency"])
    if data.get("answer"):
        ticket_data = data.get("suggested_ticket") or fallback_ticket.model_dump()
        return AssistantResponse(answer=data["answer"], resolved=bool(data.get("resolved")), articles=articles, suggested_ticket=AssistantTicket(**ticket_data), demo_mode=demo)
    if articles:
        answer = "I found these knowledge articles that may solve the issue. If they do not help, you can submit the pre-filled ticket below."
    else:
        answer = "I could not find a matching article. You can submit this as a ticket and the service desk will triage it."
    return AssistantResponse(answer=answer, resolved=False, articles=articles, suggested_ticket=fallback_ticket, demo_mode=True)


@router.post("/query")
async def natural_language_query(payload: NLQueryRequest, user=Depends(agent_roles)):
    text = payload.text.lower()
    filters: dict[str, Any] = {}
    if "p1" in text or "priority 1" in text:
        filters["priority"] = "1"
    if "unassigned" in text:
        filters["assignee_id"] = NULL_FILTER
    for state in ["new", "triage", "in_progress", "on_hold", "resolved", "closed"]:
        if state.replace("_", " ") in text or state in text:
            filters["state"] = state
    if "open" in text and "state" not in filters:
        filters["open"] = "true"
    q = None
    match = re.search(r"about\s+(.+)", text)
    if match:
        q = match.group(1)
    return {"resource": payload.resource, "query_spec": {"filters": filters, "q": q, "sort": ["-created_at"], "page": 1, "page_size": 25}, "ai_generated": True, "demo_mode": True}


async def run_analytics(repos, user: dict, question: str, spec: dict) -> tuple[dict, str]:
    from app.api.reports import run_report_definition

    result = await run_report_definition(repos, spec, user)
    return result, summarize_report(question, result)


@router.post("/analytics/ask")
async def analytics_ask(payload: AnalyticsAskRequest, request: Request, repos=Depends(get_repos), user=Depends(agent_roles)):
    spec = parse_analytics_spec(payload.question)
    data, demo = await safe_complete(request, ANALYTICS_SYSTEM, f"Question: {payload.question}\nHeuristic spec: {spec}")
    allowed = {"record_type", "filters", "group_by", "date_field", "date_bucket", "metrics", "chart_type"}
    for key, value in data.items():
        if key in allowed and value is not None:
            if key == "filters" and isinstance(value, dict):
                spec["filters"].update(value)
            else:
                spec[key] = value
    try:
        result, answer = await run_analytics(repos, user, payload.question, spec)
    except Exception:
        spec = parse_analytics_spec(payload.question)
        result, answer = await run_analytics(repos, user, payload.question, spec)
        demo = True
    return {
        "answer": answer,
        "spec": spec,
        "total": result["total"],
        "groups": result.get("groups", []),
        "series": result.get("series", []),
        "columns": result.get("columns", []),
        "rows": result.get("rows", [])[:10],
        "chart_type": spec.get("chart_type", "table"),
        "demo_mode": demo,
        "ai_generated": True,
    }


@router.get("/analytics/insights")
async def analytics_insights(repos=Depends(get_repos), user=Depends(agent_roles)):
    return {"items": await build_insights(repos), "ai_generated": True}


@router.post("/copilot/chat", response_model=CopilotResponse)
async def copilot_chat(payload: CopilotRequest, request: Request, repos=Depends(get_repos), user=Depends(agent_roles)):
    intent = detect_intent(payload.message)
    references: list[dict] = []
    suggested_actions: list[dict] = []
    data: dict | None = None
    suggested_ticket = None

    if intent == "ticket_lookup":
        number = TICKET_RE.search(payload.message).group(0)
        record = await find_ticket_by_number(repos, number)
        if record:
            subject = record.get("subject") or record.get("name") or record.get("title")
            answer = f"**{record.get('number')}** — {subject}\n\nState: `{record.get('state')}` | Priority: `{record.get('priority') or '—'}` | Assignee: `{record.get('assignee_id') or 'unassigned'}`\n\n{record.get('description', '')[:300]}"
            references = [{"record_type": "incident" if str(number).upper().startswith("INC") else "change" if str(number).upper().startswith("CHG") else "request", "id": record["id"], "label": f"{record.get('number')} {subject}"}]
            suggested_actions = [{"label": "Open record", "path": record_link(references[0]["record_type"], record["id"])}]
            return CopilotResponse(answer=answer, references=references, suggested_actions=suggested_actions, follow_ups=["Summarize this ticket", "Draft a customer reply", "Find similar incidents"], demo_mode=False)
        return CopilotResponse(answer=f"I could not find a record numbered **{number}** in this tenant.", follow_ups=["Show open incidents", "Create an incident"], demo_mode=True)

    if intent == "create_ticket":
        triage_data = heuristic_triage(payload.message, "")
        suggested_ticket = AssistantTicket(subject=payload.message[:90], description=payload.message, category=triage_data["category"], impact=triage_data["impact"], urgency=triage_data["urgency"])
        answer = "I drafted a ticket for you. Review the suggested details below and submit it from the incident form — I set a suggested category, impact, and urgency."
        suggested_actions = [{"label": "Open incident form", "path": "/incidents"}]
        return CopilotResponse(answer=answer, suggested_ticket=suggested_ticket, suggested_actions=suggested_actions, follow_ups=["Find similar incidents first", "Show me P1 incidents"], demo_mode=True)

    if intent == "insights":
        insights = await build_insights(repos)
        critical = [i for i in insights if i["severity"] == "critical"]
        answer = "Here's the current operational health snapshot:\n\n" + "\n".join(f"- **{i['title']}** — {i['detail']}" for i in insights[:8]) if insights else "Everything looks quiet — no notable signals detected."
        suggested_actions = [{"label": i["title"], "path": i["link"]} for i in insights[:5]]
        data = {"insights": insights}
        return CopilotResponse(answer=answer, suggested_actions=suggested_actions, data=data, follow_ups=["How many incidents by state?", "Show high-risk changes"], demo_mode=True)

    if intent == "analytics":
        spec = parse_analytics_spec(payload.message)
        try:
            result, answer = await run_analytics(repos, user, payload.message, spec)
            data = {"groups": result.get("groups", []), "series": result.get("series", []), "total": result["total"], "spec": spec}
            suggested_actions = [{"label": "Open in reports", "path": "/reports"}]
            return CopilotResponse(answer=answer, data=data, suggested_actions=suggested_actions, follow_ups=["Break it down by category", "Show the trend per week"], demo_mode=True)
        except Exception:
            pass

    context_refs = await retrieve_context(repos, payload.message)
    references = [{"record_type": r["record_type"], "id": r["id"], "label": r["label"], "path": record_link(r["record_type"], r["id"])} for r in context_refs]
    context_records = [
        {k: v for k, v in r["record"].items() if k in {"number", "subject", "title", "name", "state", "priority", "category", "description", "status", "severity"}}
        for r in context_refs
    ]
    history_text = "\n".join(f"{m.role}: {m.content}" for m in payload.history[-6:])
    prompt = f"Agent question: {payload.message}\nRecent conversation:\n{history_text}\nRelevant records (JSON):\n{context_records}"
    response, demo = await safe_complete(request, COPILOT_SYSTEM, prompt)
    if response.get("answer"):
        actions = [a for a in response.get("actions", []) if isinstance(a, dict) and a.get("label")]
        return CopilotResponse(answer=response["answer"], references=references, suggested_actions=actions[:5], follow_ups=list(response.get("follow_ups") or [])[:4], demo_mode=demo)

    if references:
        lines = "\n".join(f"- **{r['label']}** ({r['record_type']})" for r in references[:6])
        answer = f"I found {len(references)} related record(s):\n\n{lines}\n\nOpen a record to review it, or ask me to run analytics like 'open incidents by priority'."
        suggested_actions = [{"label": r["label"], "path": r["path"]} for r in references[:4]]
        follow_ups = ["Give me operational insights", "Open incidents by state", "Draft a reply for the top result"]
        return CopilotResponse(answer=answer, references=references, suggested_actions=suggested_actions, follow_ups=follow_ups, demo_mode=True)

    answer = (
        "I didn't find matching records. I can help you:\n\n"
        "- Look up tickets (`what is INC0001003`)\n"
        "- Run analytics (`open incidents by state`, `trend of changes per week`)\n"
        "- Surface insights (`show me operational insights`)\n"
        "- Draft tickets (`create an incident for the VPN outage`)"
    )
    return CopilotResponse(answer=answer, follow_ups=["Show me operational insights", "Open incidents by priority", "What needs my attention?"], demo_mode=True)
