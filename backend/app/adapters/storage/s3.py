"""MinIO / S3-compatible object storage adapter (boto3, path-style addressing)."""

from __future__ import annotations

from typing import Any

from botocore.config import Config
from botocore.exceptions import ClientError

from app.adapters.storage.base import StorageError, validate_storage_key

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NoSuchBucket", "NotFound"})
_BUCKET_EXISTS_CODES = frozenset({"BucketAlreadyOwnedByYou", "BucketAlreadyExists"})


def _error_code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


def _is_not_found(exc: ClientError) -> bool:
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return _error_code(exc) in _NOT_FOUND_CODES or status == 404


class S3StorageProvider:
    """S3-compatible storage provider targeting MinIO by default."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        region: str = "us-east-1",
        client: Any | None = None,
    ) -> None:
        if not bucket:
            raise ValueError("S3 bucket name is required.")
        self._bucket = bucket
        self._client = client if client is not None else self._build_client(
            endpoint_url=endpoint_url,
            access_key=access_key,
            secret_key=secret_key,
            region=region,
        )

    @staticmethod
    def _build_client(
        *, endpoint_url: str, access_key: str, secret_key: str, region: str
    ) -> Any:
        import boto3

        config = Config(
            s3={"addressing_style": "path"},
            signature_version="s3v4",
            connect_timeout=5,
            read_timeout=60,
            retries={"max_attempts": 3, "mode": "standard"},
        )
        return boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key or None,
            aws_secret_access_key=secret_key or None,
            region_name=region,
            config=config,
        )

    @property
    def bucket(self) -> str:
        return self._bucket

    def ensure_bucket(self) -> None:
        """Create the bucket if it does not exist (idempotent)."""
        try:
            self._client.head_bucket(Bucket=self._bucket)
            return
        except ClientError as exc:
            if not _is_not_found(exc):
                raise StorageError(f"Failed to inspect bucket: {self._bucket}") from exc

        try:
            self._client.create_bucket(Bucket=self._bucket)
        except ClientError as exc:
            if _error_code(exc) in _BUCKET_EXISTS_CODES:
                return
            raise StorageError(f"Failed to create bucket: {self._bucket}") from exc

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> str:
        key = validate_storage_key(key)
        try:
            self._client.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        except ClientError as exc:
            raise StorageError(f"Failed to store object: {key}") from exc
        return key

    def get_bytes(self, key: str) -> bytes:
        key = validate_storage_key(key)
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            return response["Body"].read()
        except ClientError as exc:
            if _is_not_found(exc):
                raise StorageError(f"Object not found: {key}") from exc
            raise StorageError(f"Failed to read object: {key}") from exc

    def delete(self, key: str) -> None:
        key = validate_storage_key(key)
        try:
            self._client.delete_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if _is_not_found(exc):
                return
            raise StorageError(f"Failed to delete object: {key}") from exc

    def exists(self, key: str) -> bool:
        key = validate_storage_key(key)
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
            return True
        except ClientError as exc:
            if _is_not_found(exc):
                return False
            raise StorageError(f"Failed to inspect object: {key}") from exc
