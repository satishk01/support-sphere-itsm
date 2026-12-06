from datetime import datetime, timezone
from typing import Any

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from app.domain.query import Page, QuerySpec


class MongoRepository:
    """MongoDB implementation of the same repository contract."""

    def __init__(self, db: AsyncIOMotorDatabase, collection: str):
        self.collection = db[collection]

    @staticmethod
    def _strip_mongo(doc: dict[str, Any] | None) -> dict[str, Any] | None:
        if not doc:
            return None
        return dict(doc.get("data", {}))

    def _filter(self, spec: QuerySpec) -> dict[str, Any]:
        query: dict[str, Any] = {}
        for f in spec.filters:
            key = f"data.{f.field}"
            if f.op == "eq":
                query[key] = f.value
            elif f.op == "ne":
                query[key] = {"$ne": f.value}
            elif f.op == "in":
                query[key] = {"$in": f.value}
            elif f.op == "contains":
                query[key] = {"$regex": str(f.value), "$options": "i"}
            elif f.op == "gte":
                query[key] = {"$gte": f.value}
            elif f.op == "lte":
                query[key] = {"$lte": f.value}
            elif f.op == "is_null":
                query[key] = None
            elif f.op == "not_null":
                query[key] = {"$ne": None}
        if spec.q:
            rx = {"$regex": spec.q, "$options": "i"}
            query["$or"] = [
                {"data.subject": rx}, {"data.title": rx}, {"data.name": rx},
                {"data.description": rx}, {"data.body": rx}, {"data.number": rx},
                {"data.email": rx},
            ]
        return query

    async def create(self, item: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        await self.collection.insert_one({"id": item["id"], "data": item, "created_at": now, "updated_at": now})
        return item

    async def get(self, item_id: str) -> dict[str, Any] | None:
        return self._strip_mongo(await self.collection.find_one({"id": item_id}))

    async def list(self, spec: QuerySpec) -> Page:
        query = self._filter(spec)
        sort = []
        for term in spec.sort:
            desc = term.startswith("-")
            field = term[1:] if desc else term
            sort.append((f"data.{field}", -1 if desc else 1))
        cursor = self.collection.find(query)
        if sort:
            cursor = cursor.sort(sort)
        cursor = cursor.skip((spec.page - 1) * spec.page_size).limit(spec.page_size)
        docs = await cursor.to_list(length=spec.page_size)
        total = await self.collection.count_documents(query)
        return Page(items=[self._strip_mongo(d) for d in docs], total=total, page=spec.page, page_size=spec.page_size)

    async def update(self, item_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        existing = await self.get(item_id)
        if not existing:
            return None
        existing.update(patch)
        existing["updated_at"] = datetime.now(timezone.utc).isoformat()
        sets = {f"data.{k}": v for k, v in existing.items()}
        sets["updated_at"] = datetime.now(timezone.utc).isoformat()
        await self.collection.update_one({"id": item_id}, {"$set": sets})
        return existing

    async def delete(self, item_id: str) -> bool:
        result = await self.collection.delete_one({"id": item_id})
        return result.deleted_count > 0


def create_mongo_db(uri: str, database: str) -> AsyncIOMotorDatabase:
    client = AsyncIOMotorClient(uri, serverSelectionTimeoutMS=3000)
    return client[database]
