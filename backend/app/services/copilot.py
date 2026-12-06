import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.domain.query import query_spec
from app.services.workflow import parse_dt

WORD_RE = re.compile(r"[a-zA-Z]{4,}")
TICKET_RE = re.compile(r"\b(INC|RITM|REQ|PRB|CHG|TASK|PO|TO)\d+\b", re.IGNORECASE)

RECORD_TYPES = {
    "incident": ("incidents", ["subject", "description"]),
    "request": ("requests", ["subject", "description"]),
    "problem": ("problems", ["subject", "description"]),
    "change": ("changes", ["subject", "description"]),
    "alert": ("alerts", ["title", "message"]),
    "kb_article": ("kb_articles", ["title", "body"]),
    "ci": ("cis", ["name"]),
    "asset": ("assets", ["name", "asset_tag"]),
    "service": ("services", ["name", "description"]),
    "task": ("tasks", ["subject", "description"]),
}

REPORT_TYPE_HINTS = {
    "incident": "incident", "incidents": "incident", "ticket": "incident", "tickets": "incident",
    "request": "request", "requests": "request", "ritm": "requested_item",
    "problem": "problem", "problems": "problem",
    "change": "change", "changes": "change",
    "alert": "alert", "alerts": "alert",
    "asset": "asset", "assets": "asset",
    "task": "task", "tasks": "task", "approval": "approval", "approvals": "approval",
    "ci": "ci", "cmdb": "ci", "outage": "outage", "outages": "outage",
    "contract": "contract", "contracts": "contract", "vendor": "vendor", "vendors": "vendor",
    "survey": "survey_response", "release": "release", "releases": "release",
    "improvement": "improvement", "improvements": "improvement",
}

GROUP_HINTS = {
    "state": "state", "status": "state",
    "priority": "priority", "impact": "impact", "urgency": "urgency",
    "category": "category", "assignee": "assignee_id", "group": "assignment_group_id",
    "channel": "contact_channel", "severity": "severity", "risk": "risk",
    "type": "type", "vendor": "vendor_id", "owner": "owner_id", "source": "source",
}


def keywords(text: str) -> set[str]:
    return {w.lower() for w in WORD_RE.findall(text) if len(w) >= 4}


def score_record(words: set[str], record: dict, fields: list[str]) -> int:
    haystack = " ".join(str(record.get(f, "")) for f in fields).lower()
    return sum(1 for word in words if word in haystack)


async def retrieve_context(repos, message: str, limit_per_type: int = 3) -> list[dict]:
    words = keywords(message)
    if not words:
        return []
    references: list[tuple[int, dict]] = []
    for record_type, (repo_name, fields) in RECORD_TYPES.items():
        repo = getattr(repos, repo_name, None)
        if repo is None:
            continue
        items = (await repo.list(query_spec(filters={"active": True}, page_size=100))).items
        for record in items:
            score = score_record(words, record, fields)
            if score > 0:
                label = record.get("number") or record.get("title") or record.get("name") or record.get("subject")
                references.append((score, {"record_type": record_type, "id": record["id"], "label": f"{record.get('number', '')} {label}".strip(), "record": record}))
    references.sort(key=lambda pair: -pair[0])
    seen: dict[str, int] = {}
    result = []
    for score, ref in references:
        if seen.get(ref["record_type"], 0) >= limit_per_type:
            continue
        seen[ref["record_type"]] = seen.get(ref["record_type"], 0) + 1
        result.append(ref)
        if len(result) >= 12:
            break
    return result


async def find_ticket_by_number(repos, number: str) -> dict | None:
    prefix_map = {"INC": repos.incidents, "RITM": repos.requested_items, "REQ": repos.requests, "PRB": repos.problems, "CHG": repos.changes, "TASK": repos.tasks, "PO": repos.purchase_orders, "TO": repos.transfer_orders}
    for prefix, repo in prefix_map.items():
        if number.upper().startswith(prefix):
            result = await repo.list(query_spec(filters={"number": number.upper()}, page_size=1))
            if result.items:
                return result.items[0]
            result = await repo.list(query_spec(filters={"number": number}, page_size=1))
            return result.items[0] if result.items else None
    return None


def parse_analytics_spec(question: str) -> dict[str, Any]:
    text = question.lower()
    record_type = "incident"
    for hint, mapped in REPORT_TYPE_HINTS.items():
        if re.search(rf"\b{hint}\b", text):
            record_type = mapped
            break
    group_by = None
    for hint, field in GROUP_HINTS.items():
        if re.search(rf"\b(by|per|grouped by)\s+{hint}\b", text) or re.search(rf"\b{hint}\s+(breakdown|distribution)\b", text):
            group_by = field
            break
    if not group_by:
        for hint, field in GROUP_HINTS.items():
            if re.search(rf"\beach {hint}\b", text):
                group_by = field
                break
    filters: dict[str, Any] = {}
    if "p1" in text or "priority 1" in text or "highest priority" in text:
        filters["priority"] = "1"
    elif "p2" in text or "priority 2" in text:
        filters["priority"] = "2"
    if "unassigned" in text:
        filters["assignee_id"] = "__null__"
    if "breached" in text or "sla breach" in text:
        filters["sla_breached"] = "true"
    for state in ["new", "triage", "in_progress", "on_hold", "resolved", "closed", "open"]:
        if re.search(rf"\b{state.replace('_', ' ')}\b", text):
            if state == "open":
                filters["open"] = "true"
            else:
                filters["state"] = state
            break
    if "critical" in text:
        filters["severity"] = "critical"
    date_field = None
    date_bucket = None
    if "trend" in text or "over time" in text or "per day" in text or "per week" in text or "per month" in text:
        date_field = "created_at"
        date_bucket = "month" if "per month" in text else "week" if "per week" in text else "day"
    metrics = ["count"]
    if "average" in text or "avg" in text:
        metrics.append("avg_elapsed_seconds")
    if "breach" in text:
        metrics.append("breached_count")
    return {
        "name": f"AI analytics: {question[:80]}",
        "record_type": record_type,
        "filters": filters,
        "group_by": group_by,
        "date_field": date_field,
        "date_bucket": date_bucket or "day",
        "metrics": metrics,
        "chart_type": "bar" if group_by else "table",
    }


def summarize_report(question: str, result: dict) -> str:
    total = result.get("total", 0)
    record_type = result.get("record_type", "record")
    groups = result.get("groups") or []
    if result.get("group_by") and groups:
        top = sorted(groups, key=lambda g: -g.get("count", 0))[:5]
        parts = ", ".join(f"{g['key']}: {g.get('count', 0)}" for g in top)
        return f"Found {total} {record_type} record(s). Breakdown by {result['group_by']}: {parts}."
    if result.get("series"):
        points = ", ".join(f"{s['bucket']}: {s.get('count', 0)}" for s in result["series"][-8:])
        return f"Found {total} {record_type} record(s). Trend: {points}."
    return f"Found {total} {record_type} record(s) matching your question."


def detect_intent(message: str) -> str:
    text = message.lower()
    if TICKET_RE.search(message):
        return "ticket_lookup"
    if re.search(r"\b(create|open|log|raise|submit)\b.*\b(incident|ticket|request)\b", text):
        return "create_ticket"
    if re.search(r"\b(how many|count|total)\b", text) or re.search(r"\bby \w+\b", text) or "breakdown" in text or "trend" in text:
        return "analytics"
    if re.search(r"\b(insights?|health|summary of|overview|breach(es)?|risks?|attention)\b", text):
        return "insights"
    if re.search(r"\b(find|show|list|search|look ?up)\b", text):
        return "search"
    return "general"


def record_link(record_type: str, record_id: str) -> str:
    paths = {"incident": "incidents", "request": "requests", "problem": "problems", "change": "changes", "alert": "alerts", "kb_article": "knowledge", "ci": "cmdb", "asset": "assets", "service": "services", "task": "tasks"}
    return f"/{paths.get(record_type, record_type + 's')}/{record_id}"


async def build_insights(repos) -> list[dict]:
    insights: list[dict] = []
    now = datetime.now(timezone.utc)
    incidents = (await repos.incidents.list(query_spec(filters={"active": True}, page_size=200))).items

    p1_open = [i for i in incidents if i.get("priority") == "1" and i.get("state") not in {"resolved", "closed"}]
    if p1_open:
        insights.append({"type": "p1_open", "severity": "critical", "title": f"{len(p1_open)} open P1 incident(s)", "detail": ", ".join(i.get("number", "") for i in p1_open[:5]), "link": "/incidents?priority=1"})

    unassigned = [i for i in incidents if not i.get("assignee_id") and i.get("state") not in {"resolved", "closed"}]
    if unassigned:
        insights.append({"type": "unassigned", "severity": "warning", "title": f"{len(unassigned)} unassigned incident(s)", "detail": "These tickets need triage and assignment.", "link": "/incidents?unassigned=true"})

    breached = [i for i in incidents if any(s.get("state") == "breached" for s in i.get("sla_instances", []))]
    if breached:
        insights.append({"type": "sla_breach", "severity": "critical", "title": f"{len(breached)} incident(s) with breached SLA", "detail": ", ".join(i.get("number", "") for i in breached[:5]), "link": "/incidents"})

    week_ago = now - timedelta(days=7)
    aging = [i for i in incidents if i.get("state") not in {"resolved", "closed"} and (parse_dt(i.get("created_at")) or now) < week_ago]
    if aging:
        insights.append({"type": "aging", "severity": "warning", "title": f"{len(aging)} incident(s) older than 7 days", "detail": "Consider escalation or problem review for aging tickets.", "link": "/incidents?sort=created_at"})

    categories: dict[str, int] = {}
    for i in incidents:
        if i.get("state") not in {"resolved", "closed"}:
            cat = i.get("category") or "Uncategorized"
            categories[cat] = categories.get(cat, 0) + 1
    if categories:
        top_cat = max(categories.items(), key=lambda kv: kv[1])
        insights.append({"type": "top_category", "severity": "info", "title": f"Top category: {top_cat[0]} ({top_cat[1]} open)", "detail": "Highest volume incident category right now.", "link": "/reports"})

    recurring: dict[str, list[str]] = {}
    for i in incidents:
        if i.get("state") not in {"resolved", "closed"}:
            key = f"{i.get('category', 'uncategorized')}::{i.get('ci_id') or 'none'}"
            recurring.setdefault(key, []).append(i["id"])
    candidates = [v for v in recurring.values() if len(v) >= 3]
    if candidates:
        insights.append({"type": "problem_candidate", "severity": "warning", "title": f"{len(candidates)} recurring pattern(s) detected", "detail": "Groups of 3+ open incidents sharing category/CI may warrant a problem record.", "link": "/problems"})

    alerts = (await repos.alerts.list(query_spec(filters={"active": True}, page_size=200))).items
    noisy = sorted([a for a in alerts if int(a.get("occurrence_count", 1)) >= 5], key=lambda a: -a.get("occurrence_count", 1))
    if noisy:
        insights.append({"type": "alert_noise", "severity": "info", "title": f"{len(noisy)} high-frequency alert(s)", "detail": f"Top: '{noisy[0].get('title')}' seen {noisy[0].get('occurrence_count')} times.", "link": "/alerts"})

    contracts = (await repos.contracts.list(query_spec(filters={"active": True}, page_size=200))).items
    cutoff = now + timedelta(days=60)
    expiring = [c for c in contracts if (parse_dt(c.get("ends_at")) or datetime.max.replace(tzinfo=timezone.utc)) <= cutoff and (parse_dt(c.get("ends_at")) or now) >= now]
    if expiring:
        insights.append({"type": "contract_expiry", "severity": "warning", "title": f"{len(expiring)} contract(s) expiring within 60 days", "detail": ", ".join(c.get("name", "") for c in expiring[:4]), "link": "/admin"})

    entitlements = (await repos.software_entitlements.list(query_spec(filters={"active": True}, page_size=200))).items
    over = [e for e in entitlements if int(e.get("licenses_allocated", 0)) > int(e.get("licenses_purchased", 0)) > 0]
    if over:
        insights.append({"type": "license_shortfall", "severity": "critical", "title": f"{len(over)} license shortfall(s)", "detail": ", ".join(e.get("name", "") for e in over[:4]), "link": "/admin"})

    changes = (await repos.changes.list(query_spec(filters={"active": True, "state": "submitted"}, page_size=200))).items
    high_risk = [c for c in changes if c.get("risk") == "high"]
    if high_risk:
        insights.append({"type": "cab_review", "severity": "info", "title": f"{len(high_risk)} high-risk change(s) awaiting approval", "detail": "Consider scheduling a CAB review.", "link": "/changes?state=submitted"})
    return insights
