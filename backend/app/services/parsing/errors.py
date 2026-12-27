"""Safe, user-facing PDF parsing errors."""

from __future__ import annotations


class PdfParseError(Exception):
    """Parsing failure with a stable error code and a safe message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
