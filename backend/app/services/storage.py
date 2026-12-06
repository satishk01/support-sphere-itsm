from pathlib import Path
from typing import Protocol

from app.config import Settings


class ObjectStorage(Protocol):
    backend: str

    async def put(self, key: str, content: bytes, content_type: str) -> str: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...


class LocalObjectStorage:
    backend = "local"

    def __init__(self, root: str):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        candidate = Path(key)
        if candidate.is_absolute() and candidate.exists():
            return candidate
        return self.root / key

    async def put(self, key: str, content: bytes, content_type: str) -> str:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return key

    async def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    async def delete(self, key: str) -> None:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            pass


class S3ObjectStorage:
    backend = "s3"

    def __init__(self, settings: Settings):
        import boto3

        self.bucket = settings.s3_bucket
        if not self.bucket:
            raise ValueError("S3_BUCKET must be configured for s3 attachment storage")
        self.prefix = settings.s3_prefix.strip("/")
        self.client = boto3.client("s3", region_name=settings.aws_region, endpoint_url=settings.s3_endpoint_url or None)

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    async def put(self, key: str, content: bytes, content_type: str) -> str:
        object_key = self._key(key)
        self.client.put_object(Bucket=self.bucket, Key=object_key, Body=content, ContentType=content_type)
        return key

    async def get(self, key: str) -> bytes:
        response = self.client.get_object(Bucket=self.bucket, Key=self._key(key))
        return response["Body"].read()

    async def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(key))


def create_storage(settings: Settings) -> ObjectStorage:
    if settings.attachment_storage_backend.lower() == "s3":
        return S3ObjectStorage(settings)
    return LocalObjectStorage(settings.attachment_dir)
