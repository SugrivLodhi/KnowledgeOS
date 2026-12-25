"""S3-compatible object storage (boto3 executed in a worker thread)."""

from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import get_settings


@lru_cache
def _client() -> Any:
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=s.s3_endpoint_url,
        aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key,
        region_name=s.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}, retries={"max_attempts": 3}),
    )


class ObjectStorage:
    def __init__(self, bucket: str | None = None) -> None:
        self.bucket = bucket or get_settings().s3_bucket

    async def ensure_bucket(self) -> None:
        def _ensure() -> None:
            c = _client()
            try:
                c.head_bucket(Bucket=self.bucket)
            except ClientError:
                c.create_bucket(Bucket=self.bucket)

        await asyncio.to_thread(_ensure)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(_client().put_object, Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    async def get(self, key: str) -> bytes:
        def _get() -> bytes:
            return _client().get_object(Bucket=self.bucket, Key=key)["Body"].read()

        return await asyncio.to_thread(_get)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(_client().delete_object, Bucket=self.bucket, Key=key)

    async def delete_prefix(self, prefix: str) -> int:
        def _del() -> int:
            c = _client()
            n = 0
            for page in c.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
                objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                if objs:
                    c.delete_objects(Bucket=self.bucket, Delete={"Objects": objs})
                    n += len(objs)
            return n

        return await asyncio.to_thread(_del)

    async def ping(self) -> bool:
        await asyncio.to_thread(_client().head_bucket, Bucket=self.bucket)
        return True


def get_storage() -> ObjectStorage:
    return ObjectStorage()
