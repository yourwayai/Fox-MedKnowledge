from typing import Protocol


class StorageProvider(Protocol):
    """Abstract storage interface for PDFs, rendered pages, and cropped structure images."""

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> str: ...

    def get_bytes(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...
