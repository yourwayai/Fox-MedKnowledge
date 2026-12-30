"""Build and revalidate chemical structure records from candidate assets."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.ocsr.base import OCSRProvider, OCSRResult, OCSRUnavailableError
from app.models import ChemicalStructure, DocumentAsset, DocumentPage
from app.services.chemistry.candidate_detector import CandidateDecision
from app.services.chemistry.sanity import (
    SanityReport,
    check_structure_sanity,
)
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
    bbox: list[float] | None = None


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


def structure_sanity_findings(structure: ChemicalStructure) -> list[dict[str, Any]]:
    details = structure.validation_details or {}
    sanity = details.get("sanity")
    if not isinstance(sanity, dict):
        return []
    findings = sanity.get("findings")
    if not isinstance(findings, list):
        return []
    return [item for item in findings if isinstance(item, dict) and item.get("code")]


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
    bbox: list[float] | None = None,
    context_text: str | None = None,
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
    sanity = (
        check_structure_sanity(raw_smiles, context_text=context_text)
        if validation is not None and validation.valid
        else SanityReport()
    )

    warnings = _merge_warnings(
        ocsr_warnings,
        validation.warnings if validation else [],
        sanity.warnings,
    )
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
        if sanity.requires_review and status in {"valid", "uncertain"}:
            status = "needs_review"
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
        "sanity": sanity.to_dict(),
        "revisions": [],
    }
    return StructureDraft(
        id=uuid.uuid4(),
        page_number=page_number,
        asset_id=asset_id,
        bbox=bbox,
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
    sanity: SanityReport | None = None,
    escalate_review: bool = False,
) -> None:
    """Update RDKit-derived fields without touching raw_smiles / revisions.

    ``sanity`` findings are stored in ``validation_details['sanity']``; when
    ``escalate_review`` is true (raw OCSR output, not a user correction) a
    review-level finding downgrades ``valid``/``uncertain`` to ``needs_review``.
    """
    details = dict(structure.validation_details or {})
    base_warnings = list(details.get("ocsr_warnings") or [])
    sanity = sanity or SanityReport()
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
            sanity.warnings,
        )
        details.update(
            {
                "warnings": warnings,
                "rdkit": None,
                "rdkit_version": rdkit_version(),
                "sanity": sanity.to_dict(),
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
    if (
        escalate_review
        and sanity.requires_review
        and structure.validation_status in {"valid", "uncertain"}
    ):
        structure.validation_status = "needs_review"
    warnings = _merge_warnings(
        base_warnings,
        validation.warnings,
        extra_warnings or [],
        sanity.warnings,
    )
    details.update(
        {
            "warnings": warnings,
            "rdkit": validation.details,
            "rdkit_version": rdkit_version(),
            "sanity": sanity.to_dict(),
            "validated_at": _utcnow_iso(),
        }
    )
    structure.validation_details = details


def revalidate_structure(
    structure: ChemicalStructure, *, context_text: str | None = None
) -> None:
    """Re-run RDKit on the effective (corrected or raw) SMILES.

    Sanity findings are always recorded; they only force ``needs_review`` when
    the structure is still raw OCSR output (user corrections are trusted).
    """
    smiles = effective_smiles(structure)
    if not smiles:
        apply_validation(structure, None)
        return
    validation = validate_smiles(smiles)
    sanity = (
        check_structure_sanity(smiles, context_text=context_text)
        if validation.valid
        else SanityReport()
    )
    apply_validation(
        structure,
        validation,
        sanity=sanity,
        escalate_review=not structure.user_corrected,
    )


def correct_structure_smiles(
    structure: ChemicalStructure,
    *,
    smiles: str,
    note: str | None = None,
    context_text: str | None = None,
) -> None:
    """Store a user correction separately from raw_smiles and append an audit record."""
    cleaned = (smiles or "").strip()
    validation = validate_smiles(cleaned)
    if not validation.valid:
        message = validation.warnings[0] if validation.warnings else "Invalid SMILES."
        raise StructureValidationError(message, validation.warnings)

    structure.corrected_smiles = cleaned
    structure.user_corrected = True
    sanity = check_structure_sanity(cleaned, context_text=context_text)
    apply_validation(structure, validation, sanity=sanity, escalate_review=False)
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


@dataclass
class CorrectionSnapshot:
    """User-corrected SMILES captured before a reparse rebuilds derived rows."""

    page_number: int
    bbox: list[float] | None
    corrected_smiles: str
    revisions: list[dict[str, Any]]


def _bbox_iou(first: list[float], second: list[float]) -> float:
    x0 = max(first[0], second[0])
    y0 = max(first[1], second[1])
    x1 = min(first[2], second[2])
    y1 = min(first[3], second[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    intersection = (x1 - x0) * (y1 - y0)
    area_first = max((first[2] - first[0]) * (first[3] - first[1]), 0.0)
    area_second = max((second[2] - second[0]) * (second[3] - second[1]), 0.0)
    union = area_first + area_second - intersection
    return intersection / union if union > 0 else 0.0


def _bbox_center(bbox: list[float]) -> tuple[float, float]:
    return ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)


def snapshot_user_corrections(session: Session, document_id: uuid.UUID) -> list[CorrectionSnapshot]:
    """Read user-corrected structures before a reparse deletes derived rows."""
    rows = session.execute(
        select(ChemicalStructure, DocumentAsset, DocumentPage.page_number)
        .join(DocumentAsset, DocumentAsset.id == ChemicalStructure.asset_id)
        .join(DocumentPage, DocumentPage.id == ChemicalStructure.page_id)
        .where(
            ChemicalStructure.document_id == document_id,
            ChemicalStructure.corrected_smiles.is_not(None),
        )
    ).all()
    snapshots: list[CorrectionSnapshot] = []
    for structure, asset, page_number in rows:
        smiles = (structure.corrected_smiles or "").strip()
        if not smiles:
            continue
        snapshots.append(
            CorrectionSnapshot(
                page_number=page_number,
                bbox=asset.bbox if asset is not None else None,
                corrected_smiles=smiles,
                revisions=structure_revisions(structure),
            )
        )
    return snapshots


def match_correction_snapshot(
    draft: StructureDraft, snapshots: list[CorrectionSnapshot]
) -> CorrectionSnapshot | None:
    """Match a new structure candidate to an old correction on the same page.

    Uses bbox IoU first (same figure region) and falls back to centre distance
    within a small tolerance so minor crop jitter does not lose the correction.
    """
    candidates = [item for item in snapshots if item.page_number == draft.page_number]
    if not candidates:
        return None
    if draft.bbox is not None:
        best: tuple[float, CorrectionSnapshot] | None = None
        for candidate in candidates:
            if candidate.bbox is None:
                continue
            iou = _bbox_iou(draft.bbox, candidate.bbox)
            if iou >= 0.5 and (best is None or iou > best[0]):
                best = (iou, candidate)
        if best is not None:
            return best[1]
        draft_center = _bbox_center(draft.bbox)
        tolerance = max(
            24.0,
            0.15
            * max(draft.bbox[2] - draft.bbox[0], draft.bbox[3] - draft.bbox[1]),
        )
        nearest: tuple[float, CorrectionSnapshot] | None = None
        for candidate in candidates:
            if candidate.bbox is None:
                continue
            center = _bbox_center(candidate.bbox)
            distance = (
                (draft_center[0] - center[0]) ** 2 + (draft_center[1] - center[1]) ** 2
            ) ** 0.5
            if distance <= tolerance and (nearest is None or distance < nearest[0]):
                nearest = (distance, candidate)
        if nearest is not None:
            return nearest[1]
        return None
    if len(candidates) == 1:
        return candidates[0]
    return None


def apply_carried_correction(structure: ChemicalStructure, snapshot: CorrectionSnapshot) -> bool:
    """Carry a user correction onto a freshly parsed structure (raw_smiles untouched)."""
    validation = validate_smiles(snapshot.corrected_smiles)
    if not validation.valid:
        return False
    structure.corrected_smiles = snapshot.corrected_smiles
    structure.user_corrected = True
    apply_validation(structure, validation)
    details = dict(structure.validation_details or {})
    revisions = [item for item in snapshot.revisions if isinstance(item, dict)]
    revisions.append(
        {
            "smiles": snapshot.corrected_smiles,
            "note": "Preserved across reparse by page/bbox match.",
            "at": _utcnow_iso(),
            "source": "reparse_carryover",
        }
    )
    details["revisions"] = revisions[-MAX_REVISIONS:]
    details["carryover"] = {"matched_by": "page_bbox", "from_revisions": len(snapshot.revisions)}
    structure.validation_details = details
    return True
