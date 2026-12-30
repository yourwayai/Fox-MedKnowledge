"""Default OCSR provider: capability unavailable, never fails PDF parsing."""

from __future__ import annotations

from app.adapters.ocsr.base import OCSRResult

DISABLED_MESSAGE = (
    "OCSR engine is disabled in this deployment. Enter or correct the SMILES manually "
    "to validate this structure with RDKit."
)


class DisabledOCSRProvider:
    name = "disabled"

    def is_available(self) -> bool:
        return False

    def recognize(self, image_bytes: bytes) -> OCSRResult:  # noqa: ARG002 - protocol signature
        return OCSRResult(
            raw_smiles=None,
            engine=self.name,
            engine_version=None,
            score=None,
            warnings=[DISABLED_MESSAGE],
        )
