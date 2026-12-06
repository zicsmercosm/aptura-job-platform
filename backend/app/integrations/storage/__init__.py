"""Object storage adapter: S3 (MinIO locally) or local filesystem for tests.

Files are private; downloads go through an authorised API endpoint, never public URLs."""
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class StorageProvider(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()


class S3Storage:
    def __init__(self, bucket: str, endpoint_url: str | None, region: str, access_key: str | None = None,
                 secret_key: str | None = None, sse: str | None = "AES256"):
        import boto3

        self.bucket = bucket
        creds = {"aws_access_key_id": access_key, "aws_secret_access_key": secret_key} if access_key else {}
        self.client = boto3.client("s3", endpoint_url=endpoint_url, region_name=region, **creds)
        # Explicit SSE by default. Local MinIO without a KMS rejects the header, so compose turns it off there.
        self.sse = {"ServerSideEncryption": sse} if sse else {}

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=data, ContentType=content_type, **self.sse
        )

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def ensure_bucket(self) -> None:
        existing = {b["Name"] for b in self.client.list_buckets().get("Buckets", [])}
        if self.bucket not in existing:
            self.client.create_bucket(
                Bucket=self.bucket, CreateBucketConfiguration={"LocationConstraint": self.client.meta.region_name}
            )


@lru_cache
def get_storage() -> StorageProvider:
    s = get_settings()
    if s.storage_backend == "local":
        return LocalStorage(s.local_storage_dir)
    return S3Storage(s.s3_bucket, s.s3_endpoint_url, s.aws_region, s.s3_access_key_id, s.s3_secret_access_key,
                     s.s3_server_side_encryption)
