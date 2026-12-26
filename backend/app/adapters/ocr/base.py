from dataclasses import dataclass
from typing import Protocol


@dataclass
class OCRPageResult:
    page_number: int
    text: str
    blocks: list[dict]


class OCRProvider(Protocol):
    """Protocol for optional OCR engines (e.g., PaddleOCR) used on scanned PDFs."""

    name: str

    def is_available(self) -> bool: ...

    def extract(self, image_bytes: bytes, page_number: int) -> OCRPageResult: ...
