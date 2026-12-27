from __future__ import annotations

import io

import pytest
from botocore.exceptions import ClientError

from app.adapters.storage.base import StorageError, validate_storage_key
from app.adapters.storage.factory import build_storage_provider
from app.adapters.storage.init_bucket import ensure_bucket_with_retry
from app.adapters.storage.local import LocalStorageProvider
from app.adapters.storage.s3 import S3StorageProvider
from app.core.config import Settings


def _client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": code}, "ResponseMetadata": {"HTTPStatusCode": status}},
        "TestOperation",
    )


class FakeS3Client:
    def __init__(self) -> None:
        self.buckets: set[str] = set()
        self.objects: dict[tuple[str, str], bytes] = {}
        self.content_types: dict[tuple[str, str], str] = {}
        self.create_calls = 0

    def head_bucket(self, Bucket: str) -> dict:
        if Bucket not in self.buckets:
            raise _client_error("404", 404)
        return {}

    def create_bucket(self, Bucket: str) -> dict:
        self.create_calls += 1
        self.buckets.add(Bucket)
        return {}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> dict:
        if Bucket not in self.buckets:
            raise _client_error("NoSuchBucket", 404)
        self.objects[(Bucket, Key)] = Body
        self.content_types[(Bucket, Key)] = ContentType
        return {}

    def get_object(self, *, Bucket: str, Key: str) -> dict:
        try:
            body = self.objects[(Bucket, Key)]
        except KeyError:
            raise _client_error("NoSuchKey", 404) from None
        return {"Body": io.BytesIO(body)}

    def head_object(self, *, Bucket: str, Key: str) -> dict:
        if (Bucket, Key) not in self.objects:
            raise _client_error("404", 404)
        return {}

    def delete_object(self, *, Bucket: str, Key: str) -> dict:
        self.objects.pop((Bucket, Key), None)
        return {}


def _fake_provider() -> tuple[S3StorageProvider, FakeS3Client]:
    client = FakeS3Client()
    provider = S3StorageProvider(
        endpoint_url="http://minio:9000",
        bucket="medknowledge",
        access_key="key",
        secret_key="secret",
        client=client,
    )
    return provider, client


@pytest.mark.parametrize(
    "bad_key",
    [
        "",
        " leading",
        "trailing ",
        "/abs/path.pdf",
        "dir/",
        "../escape.pdf",
        "a/../../b.pdf",
        "a//b.pdf",
        "./a.pdf",
        "a/./b.pdf",
        "a\\b.pdf",
        "a\x00b.pdf",
        "x" * 1025,
    ],
)
def test_validate_storage_key_rejects_unsafe_keys(bad_key):
    with pytest.raises(ValueError):
        validate_storage_key(bad_key)


def test_local_storage_round_trip(tmp_path):
    provider = LocalStorageProvider(tmp_path / "storage")
    key = "users/u1/documents/d1/original.pdf"

    assert provider.exists(key) is False
    assert provider.put_bytes(key, b"%PDF-1.7 demo", "application/pdf") == key
    assert provider.exists(key) is True
    assert provider.get_bytes(key) == b"%PDF-1.7 demo"
    assert (tmp_path / "storage" / key).is_file()

    provider.put_bytes(key, b"replaced")
    assert provider.get_bytes(key) == b"replaced"
    assert [p.name for p in (tmp_path / "storage" / "users/u1/documents/d1").iterdir()] == [
        "original.pdf"
    ]

    provider.delete(key)
    assert provider.exists(key) is False
    provider.delete(key)  # idempotent

    with pytest.raises(StorageError):
        provider.get_bytes(key)


def test_local_storage_blocks_path_traversal(tmp_path):
    root = tmp_path / "storage"
    provider = LocalStorageProvider(root)

    with pytest.raises(ValueError):
        provider.put_bytes("../outside.txt", b"nope")
    assert not (tmp_path / "outside.txt").exists()

    with pytest.raises(ValueError):
        provider.get_bytes("a/../../outside.txt")


def test_s3_provider_ensure_bucket_is_idempotent():
    provider, client = _fake_provider()

    provider.ensure_bucket()
    provider.ensure_bucket()

    assert client.buckets == {"medknowledge"}
    assert client.create_calls == 1


def test_s3_provider_round_trip():
    provider, client = _fake_provider()
    provider.ensure_bucket()
    key = "users/u1/documents/d1/original.pdf"

    assert provider.exists(key) is False
    assert provider.put_bytes(key, b"pdf-bytes", "application/pdf") == key
    assert provider.exists(key) is True
    assert provider.get_bytes(key) == b"pdf-bytes"
    assert client.content_types[("medknowledge", key)] == "application/pdf"

    provider.delete(key)
    assert provider.exists(key) is False
    provider.delete(key)  # idempotent

    with pytest.raises(StorageError):
        provider.get_bytes(key)


def test_s3_provider_rejects_unsafe_key_before_calling_client():
    provider, client = _fake_provider()
    provider.ensure_bucket()

    with pytest.raises(ValueError):
        provider.put_bytes("../escape.pdf", b"x")
    assert client.objects == {}


def test_s3_provider_wraps_non_not_found_errors():
    class BrokenClient:
        def get_object(self, **_kwargs):
            raise _client_error("AccessDenied", 403)

    provider = S3StorageProvider(
        endpoint_url="http://minio:9000",
        bucket="medknowledge",
        access_key="key",
        secret_key="secret",
        client=BrokenClient(),
    )
    with pytest.raises(StorageError):
        provider.get_bytes("a.pdf")


def test_ensure_bucket_with_retry_waits_for_storage():
    provider, client = _fake_provider()
    original = provider.ensure_bucket
    attempts = {"count": 0}

    def flaky_ensure_bucket() -> None:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise StorageError("not ready")
        original()

    provider.ensure_bucket = flaky_ensure_bucket  # type: ignore[method-assign]
    sleeps: list[float] = []

    ensure_bucket_with_retry(provider, attempts=5, delay_seconds=0.1, sleep=sleeps.append)

    assert attempts["count"] == 3
    assert sleeps == [0.1, 0.1]
    assert client.buckets == {"medknowledge"}


def test_ensure_bucket_with_retry_fails_after_attempts():
    provider, _client = _fake_provider()

    def always_fail() -> None:
        raise StorageError("down")

    provider.ensure_bucket = always_fail  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="not ready after 2 attempts"):
        ensure_bucket_with_retry(provider, attempts=2, delay_seconds=0.1, sleep=lambda _: None)


def test_factory_selects_backend(tmp_path):
    local = build_storage_provider(
        Settings(storage_backend="local", storage_local_path=str(tmp_path / "local"))
    )
    assert isinstance(local, LocalStorageProvider)

    s3 = build_storage_provider(
        Settings(
            storage_backend="s3",
            s3_endpoint="http://localhost:9000",
            s3_bucket="test-bucket",
            s3_access_key="key",
            s3_secret_key="secret",
        )
    )
    assert isinstance(s3, S3StorageProvider)
    assert s3.bucket == "test-bucket"
