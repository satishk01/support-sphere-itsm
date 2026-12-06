from app.config import Settings
from app.repositories.base import RepositoryContainer
from app.repositories.sqlite.repo import SQLiteRepository, create_sqlite_engine
from app.repositories.postgres.repo import PostgresRepository, create_postgres_engine
from app.repositories.mongo.repo import MongoRepository, create_mongo_db


async def create_repositories(settings: Settings) -> RepositoryContainer:
    backend = settings.db_backend.lower()
    if backend == "sqlite":
        engine = await create_sqlite_engine(settings.sqlite_path)
        return RepositoryContainer(lambda collection: SQLiteRepository(engine, collection))
    if backend in {"postgres", "postgresql"}:
        engine = await create_postgres_engine(settings.postgres_uri)
        return RepositoryContainer(lambda collection: PostgresRepository(engine, collection))
    if backend in {"mongodb", "mongo"}:
        db = create_mongo_db(settings.mongodb_uri, settings.mongodb_database)
        return RepositoryContainer(lambda collection: MongoRepository(db, collection))
    raise ValueError(f"Unsupported DB_BACKEND '{settings.db_backend}'. Use sqlite, postgresql, or mongodb.")
