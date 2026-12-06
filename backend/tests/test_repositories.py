import os
import uuid

import pytest

from app.domain.query import NULL_FILTER, query_spec
from app.repositories.sqlite.repo import SQLiteRepository, create_sqlite_engine
from app.repositories.postgres.repo import PostgresRepository, create_postgres_engine
from app.repositories.mongo.repo import MongoRepository, create_mongo_db


async def sqlite_repo(tmp_path):
    engine = await create_sqlite_engine(str(tmp_path / f"{uuid.uuid4()}.db"))
    return SQLiteRepository(engine, "things")


async def mongo_repo():
    uri = os.getenv("TEST_MONGODB_URI")
    if not uri:
        pytest.skip("TEST_MONGODB_URI not set")
    db = create_mongo_db(uri, f"supportsphere_test_{uuid.uuid4().hex[:8]}")
    return MongoRepository(db, "things")


async def postgres_repo():
    uri = os.getenv("TEST_POSTGRES_URI")
    if not uri:
        pytest.skip("TEST_POSTGRES_URI not set")
    engine = await create_postgres_engine(uri)
    return PostgresRepository(engine, f"things_{uuid.uuid4().hex[:8]}")


@pytest.fixture(params=["sqlite", "postgresql", "mongodb"])
async def repo(request, tmp_path):
    if request.param == "sqlite":
        return await sqlite_repo(tmp_path)
    if request.param == "postgresql":
        return await postgres_repo()
    return await mongo_repo()


def item(subject="Network outage", state="new", priority="1"):
    return {"id": str(uuid.uuid4()), "subject": subject, "state": state, "priority": priority, "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00"}


async def test_crud_and_neutral_query_spec(repo):
    first = await repo.create(item())
    assert (await repo.get(first["id"]))["subject"] == "Network outage"

    second = item(subject="Password reset", state="resolved", priority="3")
    await repo.create(second)

    page = await repo.list(query_spec(filters={"state": "new"}, page=1, page_size=10))
    assert page.total == 1
    assert page.items[0]["id"] == first["id"]

    searched = await repo.list(query_spec(q="password", page=1, page_size=10))
    assert searched.total == 1
    assert searched.items[0]["id"] == second["id"]

    sorted_page = await repo.list(query_spec(sort="priority", page=1, page_size=10))
    assert [x["priority"] for x in sorted_page.items] == ["1", "3"]

    await repo.update(second["id"], {"assignee_id": "user-1"})
    unassigned = await repo.list(query_spec(filters={"assignee_id": NULL_FILTER}, page=1, page_size=10))
    assert unassigned.total == 1
    assert unassigned.items[0]["id"] == first["id"]

    updated = await repo.update(first["id"], {"state": "in_progress"})
    assert updated["state"] == "in_progress"
    assert await repo.delete(first["id"]) is True
    assert await repo.get(first["id"]) is None
