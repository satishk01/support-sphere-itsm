from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.crud import get_or_404, list_records, patch_record
from app.api.deps import agent_roles, get_current_user, get_repos
from app.domain.enums import ArticleStatus
from app.domain.models import KnowledgeArticle
from app.services.workflow import audit

router = APIRouter(prefix="/kb", tags=["knowledge"])


class ArticleIn(BaseModel):
    title: str
    body: str
    category: str = "General"
    tags: list[str] = []
    status: ArticleStatus = ArticleStatus.DRAFT


class ArticlePatch(BaseModel):
    title: str | None = None
    body: str | None = None
    category: str | None = None
    tags: list[str] | None = None
    status: ArticleStatus | None = None


@router.get("")
async def list_articles(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, category: str | None = None, status: str | None = None, repos=Depends(get_repos), user=Depends(get_current_user)):
    roles = set(user.get("roles", []))
    if not roles.intersection({"agent", "manager", "admin"}):
        status = ArticleStatus.PUBLISHED.value
    return await list_records(repos.kb_articles, user, {"category": category, "status": status, "active": True}, page, page_size, sort, q, scope_end_users=False)


@router.post("", status_code=201)
async def create_article(payload: ArticleIn, repos=Depends(get_repos), user=Depends(agent_roles)):
    obj = KnowledgeArticle(**payload.model_dump(), author_id=user["id"])
    created = await repos.kb_articles.create(obj.model_dump(mode="json"))
    await audit(repos, "kb_article", created["id"], user["id"], "create", None, created)
    return created


@router.get("/search")
async def search_articles(q: str, page: int = 1, page_size: int = 10, repos=Depends(get_repos), user=Depends(get_current_user)):
    roles = set(user.get("roles", []))
    filters = {"active": True}
    if not roles.intersection({"agent", "manager", "admin"}):
        filters["status"] = ArticleStatus.PUBLISHED.value
    return await list_records(repos.kb_articles, user, filters, page, page_size, "-helpful_count", q, scope_end_users=False)


@router.get("/{article_id}")
async def get_article(article_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    article = await get_or_404(repos.kb_articles, article_id, "Article")
    roles = set(user.get("roles", []))
    if not article.get("active", True) or (article.get("status") != ArticleStatus.PUBLISHED.value and not roles.intersection({"agent", "manager", "admin"})):
        raise HTTPException(404, "Article not found")
    updated = await repos.kb_articles.update(article_id, {"views": int(article.get("views", 0)) + 1})
    return updated


@router.patch("/{article_id}")
async def patch_article(article_id: str, payload: ArticlePatch, repos=Depends(get_repos), user=Depends(agent_roles)):
    await get_or_404(repos.kb_articles, article_id, "Article")
    return await patch_record(repos.kb_articles, repos, article_id, payload.model_dump(exclude_unset=True, mode="json"), "kb_article", user["id"])


@router.delete("/{article_id}")
async def delete_article(article_id: str, repos=Depends(get_repos), user=Depends(agent_roles)):
    before = await get_or_404(repos.kb_articles, article_id, "Article")
    updated = await repos.kb_articles.update(article_id, {"active": False})
    await audit(repos, "kb_article", article_id, user["id"], "retire", before, updated)
    return {"ok": True}


@router.post("/{article_id}/helpful")
async def mark_helpful(article_id: str, repos=Depends(get_repos), user=Depends(get_current_user)):
    article = await get_or_404(repos.kb_articles, article_id, "Article")
    updated = await repos.kb_articles.update(article_id, {"helpful_count": int(article.get("helpful_count", 0)) + 1})
    await audit(repos, "kb_article", article_id, user["id"], "helpful", article, updated)
    return updated
