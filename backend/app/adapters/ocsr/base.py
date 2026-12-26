from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class OCSRResult:
    """Raw output from an optical chemical structure recognition engine."""

    raw_smiles: str | None
    engine: str
    engine_version: str | None = None
    score: float | None = None
    warnings: list[str] = field(default_factory=list)


class OCSRProvider(Protocol):
    """Protocol implemented by optional DECIMER / MolScribe adapters."""

    name: str

    def is_available(self) -> bool: ...

    def recognize(self, image_bytes: bytes) -> OCSRResult: ...


class ChemistryValidator(Protocol):
    """Protocol for SMILES syntax parsing, sanitization, and descriptor calculation."""

    def validate(self, smiles: str) -> dict: ...
