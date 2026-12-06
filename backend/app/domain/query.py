from typing import Any, Literal
from pydantic import BaseModel, Field


NULL_FILTER = "__null__"


class Filter(BaseModel):
    field: str
    op: Literal["eq", "ne", "in", "contains", "gte", "lte", "is_null", "not_null"] = "eq"
    value: Any


class QuerySpec(BaseModel):
    filters: list[Filter] = Field(default_factory=list)
    sort: list[str] = Field(default_factory=lambda: ["-created_at"])
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=200)
    q: str | None = None


class Page(BaseModel):
    items: list[dict[str, Any]]
    total: int
    page: int
    page_size: int


def parse_sort(value: str | None) -> list[str]:
    if not value:
        return ["-created_at"]
    return [part.strip() for part in value.split(",") if part.strip()]


def query_spec(page: int = 1, page_size: int = 25, sort: str | None = None, q: str | None = None, filters: dict[str, Any] | None = None) -> QuerySpec:
    fs: list[Filter] = []
    for key, value in (filters or {}).items():
        if value is None or value == "":
            continue
        if value == NULL_FILTER:
            fs.append(Filter(field=key, op="is_null", value=None))
        elif isinstance(value, list):
            fs.append(Filter(field=key, op="in", value=value))
        else:
            fs.append(Filter(field=key, op="eq", value=value))
    return QuerySpec(filters=fs, sort=parse_sort(sort), page=page, page_size=page_size, q=q)
