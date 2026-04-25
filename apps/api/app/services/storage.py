"""Thin S3 / S3-compatible (MinIO, R2) wrapper.

We use boto3 (sync) wrapped in ``asyncio.to_thread``. Async S3 SDKs
(aiobotocore) drag in additional weight and the throughput here is dominated
by the docking pipeline, not S3 — sync-in-threadpool is fine for V1.
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Callable
from typing import Any

import boto3
from botocore.config import Config as BotoConfig

from ..config import Settings, get_settings


class S3Storage:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = boto3.client(
            "s3",
            endpoint_url=self.settings.s3_endpoint,
            aws_access_key_id=self.settings.s3_access_key,
            aws_secret_access_key=self.settings.s3_secret_key,
            region_name=self.settings.s3_region,
            config=BotoConfig(signature_version="s3v4"),
        )

    def _to_thread(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        return asyncio.to_thread(functools.partial(fn, *args, **kwargs))

    async def put_text(self, key: str, body: str, *, content_type: str = "text/plain") -> str:
        await self._to_thread(
            self._client.put_object,
            Bucket=self.settings.s3_bucket,
            Key=key,
            Body=body.encode("utf-8"),
            ContentType=content_type,
        )
        return f"s3://{self.settings.s3_bucket}/{key}"

    async def get_text(self, key: str) -> str:
        resp = await self._to_thread(
            self._client.get_object,
            Bucket=self.settings.s3_bucket,
            Key=key,
        )
        return resp["Body"].read().decode("utf-8")

    @staticmethod
    def parse_ref(ref: str) -> tuple[str, str]:
        """Split ``s3://bucket/key`` into ``(bucket, key)``."""
        if not ref.startswith("s3://"):
            raise ValueError(f"not an s3 ref: {ref!r}")
        rest = ref[len("s3://"):]
        bucket, _, key = rest.partition("/")
        return bucket, key
