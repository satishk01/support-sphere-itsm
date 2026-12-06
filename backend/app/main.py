import asyncio
import logging
import time
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.provider import create_ai_provider
from app.api import ai, auth, automation, catalog, changes, cmdb, engagement, governance, incidents, integration_hub, integrations, itom, jobs, kb, metrics, platform, problems, reports, services, sla, tenancy, users
from app.api.errors import install_exception_handlers
from app.config import get_settings
from app.domain.query import query_spec
from app.repositories.factory import create_repositories
from app.seed.demo import seed_demo_data
from app.services.jobs import run_due_jobs
from app.services.tenancy import ensure_tenant_foundation, scoped_repositories, tenant_ids, tenant_scope
from app.services.workflow import refresh_sla_instances

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("supportsphere")


async def sla_ticker(app: FastAPI):
    while True:
        try:
            for tenant_id in await tenant_ids(app.state.raw_repos):
                async with tenant_scope(tenant_id):
                    repos = app.state.repos
                    for repo in [repos.incidents, repos.requests, repos.changes]:
                        page = await repo.list(query_spec(filters={"active": True}, page_size=200))
                        for ticket in page.items:
                            refreshed = refresh_sla_instances(ticket)
                            if refreshed != ticket.get("sla_instances"):
                                await repo.update(ticket["id"], {"sla_instances": refreshed})
        except Exception as exc:
            logger.warning("SLA ticker failed: %s", exc)
        await asyncio.sleep(app.state.settings.sla_tick_seconds)


async def job_ticker(app: FastAPI):
    while True:
        try:
            for tenant_id in await tenant_ids(app.state.raw_repos):
                async with tenant_scope(tenant_id):
                    await run_due_jobs(app.state.repos, app.state.settings)
        except Exception as exc:
            logger.warning("Job ticker failed: %s", exc)
        await asyncio.sleep(app.state.settings.job_tick_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.settings = settings
    app.state.raw_repos = await create_repositories(settings)
    app.state.ai_provider = create_ai_provider(settings)
    if settings.seed_demo_data:
        await seed_demo_data(app.state.raw_repos)
    default_tenant = await ensure_tenant_foundation(app.state.raw_repos)
    app.state.repos = scoped_repositories(app.state.raw_repos)
    tasks = [asyncio.create_task(sla_ticker(app)), asyncio.create_task(job_ticker(app))]
    logger.info("Started with DB backend %s, default tenant %s, and AI provider %s", settings.db_backend, default_tenant["slug"], app.state.ai_provider.name)
    yield
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
    install_exception_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.request_metrics = {"total": 0, "by_path": defaultdict(int)}
    app.state.rate_buckets = defaultdict(list)

    @app.middleware("http")
    async def observability_middleware(request: Request, call_next):
        app.state.request_metrics["total"] += 1
        app.state.request_metrics["by_path"][request.url.path] += 1
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Process-Time-Ms"] = str(int((time.perf_counter() - started) * 1000))
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    if settings.rate_limit_per_minute > 0:
        @app.middleware("http")
        async def rate_limit_middleware(request: Request, call_next):
            if request.url.path in {"/health", "/docs", "/openapi.json"}:
                return await call_next(request)
            key = request.client.host if request.client else "unknown"
            now = time.monotonic()
            bucket = app.state.rate_buckets[key]
            while bucket and bucket[0] <= now - 60:
                bucket.pop(0)
            if len(bucket) >= settings.rate_limit_per_minute:
                return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429)
            bucket.append(now)
            return await call_next(request)

    for module in [auth, tenancy, users, incidents, catalog, problems, changes, cmdb, kb, sla, metrics, ai, platform, services, engagement, itom, automation, reports, integrations, integration_hub, jobs, governance]:
        app.include_router(module.router, prefix="/api/v1")

    app.state.started_at = time.time()

    from app.api.deps import get_repos, platform_admin

    @app.get("/api/v1/ops/metrics")
    async def ops_metrics(user=Depends(platform_admin), repos=Depends(get_repos)):
        collections = {"users": repos.users, "incidents": repos.incidents, "requests": repos.requests, "tenants": repos.tenants}
        counts = {}
        for name, repo in collections.items():
            counts[name] = (await repo.list(query_spec(page_size=1))).total
        return {
            "uptime_seconds": int(time.time() - app.state.started_at),
            "requests_total": app.state.request_metrics["total"],
            "requests_by_path": dict(app.state.request_metrics["by_path"]),
            "record_counts": counts,
            "db_backend": settings.db_backend.lower(),
        }

    @app.get("/health")
    async def health():
        return {
            "status": "ok",
            "database": settings.db_backend.lower(),
            "ai_provider": app.state.ai_provider.name if hasattr(app.state, "ai_provider") else settings.ai_provider,
            "version": app.version,
        }

    @app.get("/")
    async def root():
        return {"name": settings.app_name, "docs": "/docs", "health": "/health"}

    return app


app = create_app()
