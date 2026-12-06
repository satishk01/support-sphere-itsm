from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Column, String, JSON, MetaData, Table, select, func, cast, delete as sql_delete
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine, async_sessionmaker

from app.domain.query import Page, QuerySpec

metadata = MetaData()
documents = Table(
    "documents",
    metadata,
    Column("collection", String(80), primary_key=True),
    Column("id", String(64), primary_key=True),
    Column("data", JSON, nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
)


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SQLiteRepository:
    """Generic SQLite repository. Domain objects are JSON documents, while filtering,
    sorting, and pagination are translated to SQL JSON expressions."""

    def __init__(self, engine: AsyncEngine, collection: str):
        self.engine = engine
        self.collection = collection
        self.session = async_sessionmaker(engine, expire_on_commit=False)

    def _json_field(self, field: str):
        if not field.replace("_", "").replace(".", "").isalnum():
            raise ValueError(f"Invalid filter field: {field}")
        path = "$" + "".join(f".{part}" for part in field.split("."))
        return func.json_extract(documents.c.data, path)

    def _where(self, spec: QuerySpec):
        clauses = [documents.c.collection == self.collection]
        for f in spec.filters:
            col = self._json_field(f.field)
            if f.op == "eq":
                clauses.append(col == f.value)
            elif f.op == "ne":
                clauses.append(col != f.value)
            elif f.op == "in":
                clauses.append(col.in_(f.value))
            elif f.op == "contains":
                clauses.append(cast(col, String).ilike(f"%{f.value}%"))
            elif f.op == "gte":
                clauses.append(col >= f.value)
            elif f.op == "lte":
                clauses.append(col <= f.value)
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


async def create_sqlite_engine(sqlite_path: str):
    url = sqlite_path if sqlite_path.startswith("sqlite") else f"sqlite+aiosqlite:///{sqlite_path}"
    engine = create_async_engine(url, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(metadata.create_all)
    return engine
