from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Column, Float, MetaData, String, Table, cast, delete as sql_delete, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.domain.query import Page, QuerySpec

metadata = MetaData()
documents = Table(
    "documents",
    metadata,
    Column("collection", String(80), primary_key=True),
    Column("id", String(64), primary_key=True),
    Column("data", JSONB, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
)


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_text(value: Any) -> Any:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return None
    return value


class PostgresRepository:
    """Generic PostgreSQL JSONB repository with the same document contract as SQLite/MongoDB."""

    def __init__(self, engine: AsyncEngine, collection: str):
        self.engine = engine
        self.collection = collection
        self.session = async_sessionmaker(engine, expire_on_commit=False)

    def _json_field(self, field: str):
        if not field.replace("_", "").replace(".", "").isalnum():
            raise ValueError(f"Invalid filter field: {field}")
        path = "{" + ",".join(field.split(".")) + "}"
        return documents.c.data.op("#>>")(path)

    def _where(self, spec: QuerySpec):
        clauses = [documents.c.collection == self.collection]
        for f in spec.filters:
            col = self._json_field(f.field)
            if isinstance(f.value, (int, float)) and not isinstance(f.value, bool) and f.op in {"eq", "ne", "in", "gte", "lte"}:
                col = cast(col, Float)
                value = f.value
            else:
                value = json_text(f.value)
            if f.op == "eq":
                clauses.append(col == value)
            elif f.op == "ne":
                clauses.append(col != value)
            elif f.op == "in":
                values = [float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else json_text(x) for x in f.value]
                clauses.append(col.in_(values))
            elif f.op == "contains":
                clauses.append(col.ilike(f"%{f.value}%"))
            elif f.op == "gte":
                clauses.append(col >= value)
            elif f.op == "lte":
                clauses.append(col <= value)
            elif f.op == "is_null":
                clauses.append(col.is_(None))
            elif f.op == "not_null":
                clauses.append(col.isnot(None))
        if spec.q:
            clauses.append(cast(documents.c.data, String).ilike(f"%{spec.q}%"))
        return clauses

    async def create(self, item: dict[str, Any]) -> dict[str, Any]:
        now = utc_iso()
        async with self.session() as session:
            await session.execute(documents.insert().values(collection=self.collection, id=item["id"], data=item, created_at=now, updated_at=now))
            await session.commit()
        return item

    async def get(self, item_id: str) -> dict[str, Any] | None:
        async with self.session() as session:
            result = await session.execute(select(documents.c.data).where(documents.c.collection == self.collection, documents.c.id == item_id))
            row = result.first()
            return dict(row[0]) if row else None

    async def list(self, spec: QuerySpec) -> Page:
        clauses = self._where(spec)
        stmt = select(documents.c.data).where(*clauses)
        count_stmt = select(func.count()).select_from(documents).where(*clauses)
        for term in spec.sort:
            desc = term.startswith("-")
            field = term[1:] if desc else term
            col = self._json_field(field)
            stmt = stmt.order_by(col.desc() if desc else col.asc())
        stmt = stmt.offset((spec.page - 1) * spec.page_size).limit(spec.page_size)
        async with self.session() as session:
            total = (await session.execute(count_stmt)).scalar_one()
            rows = (await session.execute(stmt)).scalars().all()
        return Page(items=[dict(x) for x in rows], total=total, page=spec.page, page_size=spec.page_size)

    async def update(self, item_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        async with self.session() as session:
            result = await session.execute(select(documents.c.data).where(documents.c.collection == self.collection, documents.c.id == item_id))
            row = result.first()
            if not row:
                return None
            data = dict(row[0])
            data.update(patch)
            data["updated_at"] = datetime.now(timezone.utc).isoformat()
            await session.execute(documents.update().where(documents.c.collection == self.collection, documents.c.id == item_id).values(data=data, updated_at=utc_iso()))
            await session.commit()
            return data

    async def delete(self, item_id: str) -> bool:
        async with self.session() as session:
            result = await session.execute(sql_delete(documents).where(documents.c.collection == self.collection, documents.c.id == item_id))
            await session.commit()
            return bool(result.rowcount)


async def create_postgres_engine(postgres_uri: str):
    engine = create_async_engine(postgres_uri, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all)
    return engine
