"""Optical Chemical Structure Recognition (OCSR) adapter contracts.

OCSR engines (DECIMER / MolScribe) are optional, heavy dependencies with their
own code and model-weight licenses. The core image only ships the disabled
provider; see ADR-0004 before enabling an engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class OCSRUnavailableError(RuntimeError):
    """Raised when an optional OCSR engine or its weights are not installed."""

    def __init__(self, engine: str, message: str | None = None) -> None:
        self.engine = engine
        self.message = message or (
            f"OCSR engine '{engine}' is not available in this deployment. "
            "Install its optional extra or enter SMILES manually."
        )
        super().__init__(self.message)


@dataclass
class OCSRResult:
    """Raw output from an optical chemical structure recognition engine."""

    raw_smiles: str | None
    engine: str
    engine_version: str | None = None
    score: float | None = None
    warnings: list[str] = field(default_factory=list)


class OCSRProvider(Protocol):
    """Protocol implemented by the disabled and optional DECIMER / MolScribe adapters."""

    name: str

    def is_available(self) -> bool: ...

    def recognize(self, image_bytes: bytes) -> OCSRResult: ...


class ChemistryValidator(Protocol):
    """Protocol for SMILES syntax parsing, sanitization, and descriptor calculation."""

    def validate(self, smiles: str) -> dict: ...
