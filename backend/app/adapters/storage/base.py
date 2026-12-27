"""Abstract storage interface for PDFs, rendered pages, and cropped structure images."""

from typing import Protocol


class StorageError(RuntimeError):
    """Raised when an object storage operation fails."""


def validate_storage_key(key: str) -> str:
    """Validate an object key as a safe relative path.

    Rejects absolute paths, traversal segments, backslashes, NUL bytes and
    empty segments so local-disk fallback cannot escape its root directory.
    """
    if not isinstance(key, str) or not key or key != key.strip():
        raise ValueError("Storage key must be a non-empty string without surrounding whitespace.")
    if len(key) > 1024:
        raise ValueError("Storage key is too long (max 1024 characters).")
    if "\\" in key or "\x00" in key:
        raise ValueError("Storage key contains forbidden characters.")
    if key.startswith("/") or key.endswith("/"):
        raise ValueError("Storage key must be a relative object key, not a directory path.")
    parts = key.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Storage key contains empty or relative path segments.")
    return key


class StorageProvider(Protocol):
    """Abstract storage interface for PDFs, rendered pages, and cropped structure images."""

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> str: ...

    def get_bytes(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...
