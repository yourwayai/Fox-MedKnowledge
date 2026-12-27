"""Initialize the S3/MinIO bucket before the API starts (docker compose minio-init job)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from app.adapters.storage.factory import build_storage_provider
from app.adapters.storage.s3 import S3StorageProvider
from app.core.config import get_settings

logger = logging.getLogger(__name__)


def ensure_bucket_with_retry(
    provider: S3StorageProvider,
    *,
    attempts: int = 30,
    delay_seconds: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Retry bucket creation while MinIO is still booting."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            provider.ensure_bucket()
            logger.info("Object storage bucket '%s' is ready.", provider.bucket)
            return
        except Exception as exc:  # noqa: BLE001 - retried until timeout
            last_error = exc
            logger.warning(
                "Waiting for object storage (attempt %s/%s): %s",
                attempt,
                attempts,
                type(exc).__name__,
            )
            if attempt < attempts:
                sleep(delay_seconds)
    raise RuntimeError(
        f"Object storage bucket '{provider.bucket}' was not ready after {attempts} attempts."
    ) from last_error


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = get_settings()
    if settings.storage_backend != "s3":
        logger.info(
            "STORAGE_BACKEND=%s; no S3 bucket initialization needed.",
            settings.storage_backend,
        )
        return 0
    provider = build_storage_provider(settings)
    if not isinstance(provider, S3StorageProvider):
        raise RuntimeError("Expected S3StorageProvider for STORAGE_BACKEND=s3.")
    ensure_bucket_with_retry(provider)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
