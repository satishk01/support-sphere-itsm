# SupportSphere ITSM

SupportSphere is a web-based IT Service Management platform with an agent workspace and an end-user self-service portal. It includes incidents, request fulfillment, problems, changes, CMDB/service model, knowledge, SLAs, tasks, approvals, attachments, surveys, releases, assets/contracts, alerts, dashboards, audit history, RBAC, and AI assistance that degrades safely to demo mode when no AI key is configured.

## Quick start

### Windows (one command)

```bat
run.bat
```

### macOS/Linux/Git Bash

```bash
./run.sh
```

The app opens at <http://localhost:5173>. API documentation is at <http://localhost:8000/docs>.

### Manual two-terminal start

Backend:

```bash
cd backend
python -m venv ../.venv
# Windows: ../.venv/Scripts/activate
source ../.venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

## Seeded demo credentials

All seeded users use password `Password123!`.

| Role | Email |
| --- | --- |
| Admin | `admin@example.com` |
| Manager | `manager@example.com` |
| Agent | `agent@example.com` |
| End user | `user@example.com` |

The seed is idempotent and creates groups, routing rules, skills/on-call data, SLA definitions, catalog items, CIs with relationships, services/offerings, maintenance windows, knowledge articles, incidents, a request, a problem, a change, a satisfaction survey, an approval flow, a workflow rule, a shared report, a simulated discovery source, and an inactive webhook example.

## Database switching

All data access is behind repository interfaces in `backend/app/repositories`. Routers and services do not import SQLite or MongoDB drivers. `backend/app/repositories/factory.py` chooses the concrete implementation at startup.

### SQLite (default, zero external services)

```bash
DB_BACKEND=sqlite
SQLITE_PATH=./itsm.db
```

### MongoDB

Start MongoDB, then run the same application with:

```bash
DB_BACKEND=mongodb
MONGODB_URI=mongodb://localhost:27017
MONGODB_DATABASE=supportsphere
```

A Mongo-only compose file is available in `backend/docker-compose.yml`:

```bash
cd backend
docker compose up mongo
```

The admin screen reads `/health` and displays the live backend (`SQLite` or `MongoDB`).

## Docker packaging

The root compose file starts backend + frontend with SQLite by default:

```bash
docker compose up --build
```

Open <http://localhost:8080>.

To run the same app against MongoDB:

```bash
DB_BACKEND=mongodb docker compose --profile mongodb up --build
```

## AI configuration

AI endpoints are provider-agnostic and configured with environment variables:

```bash
AI_PROVIDER=openai       # or anthropic / mock
AI_API_KEY=your-key
AI_MODEL=gpt-4o-mini
```

Anthropic uses `ANTHROPIC_MODEL`. If no key is configured, the mock provider and deterministic heuristics keep every workflow available in clearly labeled demo mode.

Implemented assistance:

- incident triage suggestions (category, impact, urgency, assignment group)
- ticket summaries for handoff
- suggested knowledge articles
- draft customer replies/resolution text
- similar incident detection / problem candidate flag
- self-service assistant with pre-filled ticket creation
- natural-language list query translation (basic heuristic implementation)

AI never silently changes records. Suggestions are shown in the ticket AI panel and must be accepted or applied by the agent.

## Integration configuration

Outbound webhooks and Slack/Teams endpoints are configured in **Admin → Integrations**. Event filters accept patterns such as `incident.*` or `approval.*`, and deliveries are tracked with status, response details, attempts, and manual retry.

SMTP delivery uses environment variables rather than storing mail credentials in the database:

```bash
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=supportsphere
SMTP_PASSWORD=your-secret
SMTP_FROM=supportsphere@example.com
SMTP_USE_TLS=true
```

If SMTP is not configured, test deliveries are recorded as `skipped` without breaking ticket workflows.

## Module overview

- **Incidents**: impact × urgency priority matrix, assignment rules/on-call routing, parent/child and related links, major-incident controls, resolve/reopen, SLA countdown, audit timeline.
- **Catalog/requests**: catalog item variable schemas generate portal forms; each submission creates a request, requested item, fulfillment task, and optional approval.
- **Problems**: link incidents, structured RCA fields, known-error publishing to the knowledge base, and recurring-incident candidate detection.
- **Changes**: state machine, planned windows, maintenance/blackout awareness, conflict detection, schedule view, standard-change templates, risk assessments/scoring, CAB meetings, and post-implementation reviews.
- **Collaboration**: public/internal comments, attachments, tasks, approvals, notifications, saved list views, and audit history shared across record types.
- **CMDB/service model**: CI CRUD, typed relationships, impact view, generated service maps, business/technical services, offerings, outages, and maintenance windows.
- **Knowledge**: markdown articles, templates, review/publish workflow with version snapshots, subscriptions, search, views/helpful counts, and editor for agents.
- **SLA/OLA**: priority/type matching, agreement types (SLA/OLA/underpinning contract), record conditions, business schedules, ticket SLA instances, background breach updates, pause-on-hold, escalation groups, and recalculation.
- **Workspace/reporting**: priority/category breakdowns, SLA risk, aging work, task/approval/request/outage counts, queues, saved views, task and approval inboxes, saved report definitions, ad-hoc grouping/metrics/date buckets, and CSV export.
- **Portal**: catalog, requested-item visibility, ticket updates/comments, attachments, knowledge, virtual assistant, and post-resolution surveys.
- **Automation**: assignment rules, skills, on-call shifts, virtual-agent intake, configurable workflow rules/conditions/actions, sequential approval flows, workflow execution history, surveys, improvement initiatives, and release records.
- **Integrations**: generic outbound webhooks, Slack/Teams message webhooks, SMTP-backed email endpoints, delivery status/retry history, and an inbound-email foundation that creates comments or incidents.
- **Procurement/asset lifecycle**: stockrooms, purchase orders with asset receipt, transfer orders, disposal, and software-entitlement reconciliation.
- **Enterprise/operations**: users/identity profile fields, vendors, contracts, assets, simulated/imported/API/cloud discovery sources, agentless HTTP/TCP/DNS checks, AWS EC2 discovery via boto3 (optional Azure/GCP SDK adapters), reconciliation rules, monitoring connectors, alert deduplication/correlation rules/maintenance suppression, and process snapshots.
- **SaaS platform**: multi-tenant isolation, tenant provisioning with seat limits, usage metering, onboarding checklists, tenant data export/import, scheduled jobs, encrypted integration secrets, request metrics, rate limiting, and security headers.
- **AI co-pilot and analytics**: agent co-pilot chat (ticket lookup by number, natural-language analytics, operational insights, ticket drafting, record references with links), a natural-language analytics endpoint (`/ai/analytics/ask`) that compiles questions into report specs, and an insights engine (`/ai/analytics/insights`) surfacing P1s, SLA breaches, aging tickets, recurring patterns, alert noise, expiring contracts, license shortfalls, and CAB-worthy changes. Works with the mock provider offline and upgrades automatically when `AI_PROVIDER` + `AI_API_KEY` are set.
- **Admin**: users, groups, SLA definitions, catalog items, services/offerings, schedules/windows, routing/skills/on-call, vendors/contracts/assets, surveys, workflow rules, approval flows, reports, integrations, inbound email, discovery sources/runs/resources, change templates, CAB meetings, procurement, knowledge templates, reconciliation/alert rules, monitoring connectors, service maps, and runtime indicators.

## API conventions

The API is versioned under `/api/v1`. List endpoints support:

- `page`, `page_size`
- `sort=field,-field`
- field filters such as `state=new&priority=1`
- text search with `q`

List responses use `{ items, total, page, page_size }`. Errors use `{ error: { code, message, details } }`. Interactive OpenAPI docs are available at `/docs`.

## Tests

Backend:

```bash
cd backend
python -m pytest -q
```

The repository test suite is parameterized for SQLite and MongoDB. SQLite always runs; MongoDB runs when `TEST_MONGODB_URI` is set.

Frontend:

```bash
cd frontend
npm test
npm run build
```

## Project structure

```text
backend/
  app/
    api/             FastAPI routers and dependencies
    domain/          backend-agnostic Pydantic models, enums, query spec
    repositories/    repository interfaces plus sqlite/mongo implementations
    services/        priority matrix, SLA logic, workflows, security
    ai/              provider abstraction and prompts
    seed/            idempotent demo data
frontend/
  src/
    api/             typed API client and shared types
    components/      reusable DataTable, chips, badges
    features/        module-specific pages/configuration
    layouts/         agent AppShell and portal PortalShell
    pages/           login, list, and ticket detail pages
    store/           auth/session state
```

## Notes and future work

The platform now includes multi-tenant SaaS foundations, configurable workflow rules and visual flows, staged approval flows, reporting/dashboards/subscriptions, integration hub (secrets, import/transform, mailbox polling, retry queues), cloud/agentless discovery with reconciliation and service maps, alert correlation, procurement/asset lifecycle, and tenant metering/backup. Remaining enterprise-depth gaps include SAML/OIDC/MFA/SCIM SSO, granular field-level ACLs, a drag-and-drop workflow designer, and native mobile/offline use.

Cloud discovery: AWS works out of the box via `boto3` (included). Azure requires `azure-identity` + `azure-mgmt-compute`, and GCP requires `google-cloud-compute`; install those extras when enabling those providers.
