"""Storage provider selection based on application settings."""

from __future__ import annotations

from functools import lru_cache

from app.adapters.storage.base import StorageProvider
from app.adapters.storage.local import LocalStorageProvider
from app.adapters.storage.s3 import S3StorageProvider
from app.core.config import Settings, get_settings


def build_storage_provider(settings: Settings) -> StorageProvider:
    if settings.storage_backend == "local":
        return LocalStorageProvider(settings.storage_local_path)
    return S3StorageProvider(
        endpoint_url=settings.s3_endpoint,
        bucket=settings.s3_bucket,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        region=settings.s3_region,
    )


@lru_cache
def get_storage_provider() -> StorageProvider:
    return build_storage_provider(get_settings())
