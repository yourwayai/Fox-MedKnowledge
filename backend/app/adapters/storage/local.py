"""Local disk storage fallback (dev/tests without MinIO)."""

from __future__ import annotations

import os
import tempfile
from contextlib import suppress
from pathlib import Path

from app.adapters.storage.base import StorageError, validate_storage_key


class LocalStorageProvider:
    """Stores objects under a single root directory using atomic writes."""

    def __init__(self, root_dir: str | Path) -> None:
        self._root = Path(root_dir).expanduser().resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    def _resolve(self, key: str) -> Path:
        safe_key = validate_storage_key(key)
        target = (self._root / safe_key).resolve()
        if not target.is_relative_to(self._root):
            raise ValueError("Storage key escapes the storage root.")
        return target

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> str:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as tmp_file:
                tmp_file.write(data)
            os.replace(tmp_name, target)
        except BaseException:
            with suppress(OSError):
                os.unlink(tmp_name)
            raise
        return key

    def get_bytes(self, key: str) -> bytes:
        target = self._resolve(key)
        try:
            return target.read_bytes()
        except FileNotFoundError as exc:
            raise StorageError(f"Object not found: {key}") from exc

    def delete(self, key: str) -> None:
        target = self._resolve(key)
        with suppress(FileNotFoundError):
            target.unlink()

    def exists(self, key: str) -> bool:
        return self._resolve(key).is_file()
