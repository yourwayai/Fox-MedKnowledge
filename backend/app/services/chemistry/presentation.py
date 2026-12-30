"""Map chemical structure rows to API responses (shared by documents/structures APIs)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ChemicalStructure, DocumentAsset, DocumentPage
from app.schemas.structure import StructureResponse, StructureRevisionResponse
from app.services.chemistry.structures import (
    effective_smiles,
    structure_revisions,
    structure_warnings,
)
from app.services.chemistry.validator import svg_cache_version


def build_structure_response(
    structure: ChemicalStructure,
    asset: DocumentAsset | None,
    page_number: int,
) -> StructureResponse:
    effective = effective_smiles(structure)
    can_render = effective is not None and structure.validation_status in {"valid", "uncertain"}
    rendered_url = (
        f"/api/v1/structures/{structure.id}/image?v={svg_cache_version(effective)}"
        if can_render
        else None
    )
    revisions = [
        StructureRevisionResponse(
            smiles=str(item.get("smiles") or ""),
            note=item.get("note") if isinstance(item.get("note"), str) else None,
            at=item.get("at") if isinstance(item.get("at"), str) else None,
            source=item.get("source") if isinstance(item.get("source"), str) else None,
        )
        for item in structure_revisions(structure)
        if item.get("smiles")
    ]
    return StructureResponse(
        id=structure.id,
        document_id=structure.document_id,
        page_id=structure.page_id,
        page_number=page_number,
        asset_id=structure.asset_id,
        bbox=asset.bbox if asset is not None else None,
        caption=asset.caption if asset is not None else None,
        ocsr_engine=structure.ocsr_engine,
        engine_version=structure.engine_version,
        raw_smiles=structure.raw_smiles,
        corrected_smiles=structure.corrected_smiles,
        effective_smiles=effective,
        canonical_smiles=structure.canonical_smiles,
        isomeric_smiles=structure.isomeric_smiles,
        inchi=structure.inchi,
        inchikey=structure.inchikey,
        molecular_formula=structure.molecular_formula,
        molecular_weight=(
            float(structure.molecular_weight) if structure.molecular_weight is not None else None
        ),
        validation_status=structure.validation_status,
        warnings=structure_warnings(structure),
        revisions=revisions,
        user_corrected=structure.user_corrected,
        asset_image_url=(
            f"/api/v1/documents/{structure.document_id}/assets/{structure.asset_id}/image"
            if asset is not None
            else None
        ),
        rendered_image_url=rendered_url,
        created_at=structure.created_at,
    )


def structure_rows_for_document(
    db: Session, document_id: uuid.UUID
) -> list[tuple[ChemicalStructure, DocumentAsset | None, int]]:
    rows = db.execute(
        select(ChemicalStructure, DocumentAsset, DocumentPage.page_number)
        .outerjoin(DocumentAsset, DocumentAsset.id == ChemicalStructure.asset_id)
        .join(DocumentPage, DocumentPage.id == ChemicalStructure.page_id)
        .where(ChemicalStructure.document_id == document_id)
        .order_by(DocumentPage.page_number, ChemicalStructure.created_at, ChemicalStructure.id)
    ).all()
    return [(row[0], row[1], row[2]) for row in rows]
