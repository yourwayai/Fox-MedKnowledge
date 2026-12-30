"""Build and revalidate chemical structure records from candidate assets."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.adapters.ocsr.base import OCSRProvider, OCSRResult, OCSRUnavailableError
from app.models import ChemicalStructure
from app.services.chemistry.candidate_detector import CandidateDecision
from app.services.chemistry.validator import (
    ChemistryValidation,
    rdkit_version,
    validate_smiles,
)

LOW_CONFIDENCE_THRESHOLD = 0.5
MAX_REVISIONS = 50


class StructureValidationError(ValueError):
    """Raised when a user-supplied SMILES correction cannot be parsed by RDKit."""

    def __init__(self, message: str, warnings: list[str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.warnings = warnings or []


@dataclass
class StructureDraft:
    id: uuid.UUID
    page_number: int
    asset_id: uuid.UUID
    ocsr_engine: str
    engine_version: str | None
    raw_smiles: str | None
    canonical_smiles: str | None
    isomeric_smiles: str | None
    inchi: str | None
    inchikey: str | None
    molecular_formula: str | None
    molecular_weight: Decimal | None
    validation_status: str
    validation_details: dict[str, Any]


def effective_smiles(structure: ChemicalStructure) -> str | None:
    """Return the user-corrected SMILES when present, otherwise the raw OCSR output."""
    corrected = (structure.corrected_smiles or "").strip()
    if corrected:
        return corrected
    raw = (structure.raw_smiles or "").strip()
    return raw or None


def structure_warnings(structure: ChemicalStructure) -> list[str]:
    details = structure.validation_details or {}
    warnings = details.get("warnings")
    if isinstance(warnings, list):
        return [str(item) for item in warnings if item]
    return []


def structure_revisions(structure: ChemicalStructure) -> list[dict[str, Any]]:
    details = structure.validation_details or {}
    revisions = details.get("revisions")
    if isinstance(revisions, list):
        return [item for item in revisions if isinstance(item, dict)]
    return []


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _merge_warnings(*groups: list[str] | list[Any]) -> list[str]:
    merged: list[str] = []
    for group in groups:
        for item in group:
            text = str(item).strip()
            if text and text not in merged:
                merged.append(text)
    return merged


def build_structure_draft(
    *,
    page_number: int,
    asset_id: uuid.UUID,
    image_png: bytes,
    decision: CandidateDecision,
    provider: OCSRProvider,
) -> StructureDraft:
    """Run OCSR (or the disabled provider) + RDKit on one candidate asset.

    OCSR failures are converted into warnings so a heavy optional engine can never
    break the main PDF parsing job.
    """
    try:
        result = provider.recognize(image_png)
    except OCSRUnavailableError as exc:
        result = OCSRResult(
            raw_smiles=None,
            engine=provider.name,
            engine_version=None,
            warnings=[exc.message],
        )
    except Exception:  # noqa: BLE001 - optional engine must not fail PDF parsing
        result = OCSRResult(
            raw_smiles=None,
            engine=provider.name,
            engine_version=None,
            warnings=[f"OCSR engine '{provider.name}' failed on this image."],
        )

    raw_smiles = (result.raw_smiles or "").strip() or None
    ocsr_warnings = list(result.warnings)
    validation = validate_smiles(raw_smiles) if raw_smiles else None

    warnings = _merge_warnings(ocsr_warnings, validation.warnings if validation else [])
    status = "needs_review"
    if validation is not None:
        if validation.status == "invalid":
            status = "invalid"
        elif validation.status == "uncertain":
            status = "uncertain"
        elif result.score is not None and result.score < LOW_CONFIDENCE_THRESHOLD:
            status = "needs_review"
            warnings = _merge_warnings(
                warnings,
                [
                    "OCSR confidence is low; verify the structure against the source figure."
                ],
            )
        else:
            status = "valid"
    elif not raw_smiles:
        warnings = _merge_warnings(
            warnings,
            ["No SMILES was recognized; enter or correct the SMILES manually."],
        )

    validation_details = {
        "candidate": decision.to_dict(),
        "ocsr_warnings": ocsr_warnings,
        "warnings": warnings,
        "rdkit": validation.details if validation else None,
        "rdkit_version": rdkit_version(),
        "revisions": [],
    }
    return StructureDraft(
        id=uuid.uuid4(),
        page_number=page_number,
        asset_id=asset_id,
        ocsr_engine=result.engine or provider.name,
        engine_version=result.engine_version,
        raw_smiles=raw_smiles,
        canonical_smiles=validation.canonical_smiles if validation else None,
        isomeric_smiles=validation.isomeric_smiles if validation else None,
        inchi=validation.inchi if validation else None,
        inchikey=validation.inchikey if validation else None,
        molecular_formula=validation.molecular_formula if validation else None,
        molecular_weight=validation.molecular_weight if validation else None,
        validation_status=status,
        validation_details=validation_details,
    )


def apply_validation(
    structure: ChemicalStructure,
    validation: ChemistryValidation | None,
    *,
    extra_warnings: list[str] | None = None,
) -> None:
    """Update RDKit-derived fields without touching raw_smiles / revisions."""
    details = dict(structure.validation_details or {})
    base_warnings = list(details.get("ocsr_warnings") or [])
    if validation is None:
        structure.canonical_smiles = None
        structure.isomeric_smiles = None
        structure.inchi = None
        structure.inchikey = None
        structure.molecular_formula = None
        structure.molecular_weight = None
        structure.validation_status = "needs_review"
        warnings = _merge_warnings(
            base_warnings,
            ["No SMILES is available; enter or correct the SMILES manually."],
            extra_warnings or [],
        )
        details.update(
            {
                "warnings": warnings,
                "rdkit": None,
                "rdkit_version": rdkit_version(),
                "validated_at": _utcnow_iso(),
            }
        )
        structure.validation_details = details
        return

    structure.canonical_smiles = validation.canonical_smiles
    structure.isomeric_smiles = validation.isomeric_smiles
    structure.inchi = validation.inchi
    structure.inchikey = validation.inchikey
    structure.molecular_formula = validation.molecular_formula
    structure.molecular_weight = validation.molecular_weight
    if validation.status == "invalid":
        structure.validation_status = "invalid"
    elif validation.status == "uncertain":
        structure.validation_status = "uncertain"
    else:
        structure.validation_status = "valid"
    warnings = _merge_warnings(base_warnings, validation.warnings, extra_warnings or [])
    details.update(
        {
            "warnings": warnings,
            "rdkit": validation.details,
            "rdkit_version": rdkit_version(),
            "validated_at": _utcnow_iso(),
        }
    )
    structure.validation_details = details


def revalidate_structure(structure: ChemicalStructure) -> None:
    """Re-run RDKit on the effective (corrected or raw) SMILES."""
    smiles = effective_smiles(structure)
    if not smiles:
        apply_validation(structure, None)
        return
    validation = validate_smiles(smiles)
    apply_validation(structure, validation)


def correct_structure_smiles(
    structure: ChemicalStructure,
    *,
    smiles: str,
    note: str | None = None,
) -> None:
    """Store a user correction separately from raw_smiles and append an audit record."""
    cleaned = (smiles or "").strip()
    validation = validate_smiles(cleaned)
    if not validation.valid:
        message = validation.warnings[0] if validation.warnings else "Invalid SMILES."
        raise StructureValidationError(message, validation.warnings)

    structure.corrected_smiles = cleaned
    structure.user_corrected = True
    apply_validation(structure, validation)
    details = dict(structure.validation_details or {})
    revisions = [item for item in details.get("revisions") or [] if isinstance(item, dict)]
    revisions.append(
        {
            "smiles": cleaned,
            "note": (note or "").strip() or None,
            "at": _utcnow_iso(),
            "source": "user_correction",
        }
    )
    details["revisions"] = revisions[-MAX_REVISIONS:]
    structure.validation_details = details
