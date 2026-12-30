"""Chemical Structures API: list/detail, revalidate, correct SMILES, parse, SVG image."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user_id
from app.db.session import get_db
from app.models import ChemicalStructure, Document, DocumentAsset, DocumentPage
from app.schemas.structure import (
    StructureParseRequest,
    StructureParseResponse,
    StructurePatchRequest,
    StructureResponse,
)
from app.services.chemistry.presentation import build_structure_response
from app.services.chemistry.sanity import build_context_text
from app.services.chemistry.structures import (
    StructureValidationError,
    correct_structure_smiles,
    effective_smiles,
    revalidate_structure,
)
from app.services.chemistry.validator import (
    rdkit_version,
    render_svg,
    validate_smiles,
)

router = APIRouter(prefix="/structures", tags=["structures"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUserId = Annotated[uuid.UUID, Depends(get_current_user_id)]


def _get_owned_structure(
    db: Session, user_id: uuid.UUID, structure_id: uuid.UUID
) -> tuple[ChemicalStructure, DocumentAsset | None, int]:
    row = db.execute(
        select(ChemicalStructure, DocumentAsset, DocumentPage.page_number)
        .join(Document, Document.id == ChemicalStructure.document_id)
        .outerjoin(DocumentAsset, DocumentAsset.id == ChemicalStructure.asset_id)
        .join(DocumentPage, DocumentPage.id == ChemicalStructure.page_id)
        .where(ChemicalStructure.id == structure_id, Document.user_id == user_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Structure not found.")
    return row[0], row[1], row[2]


def _response(
    structure: ChemicalStructure, asset: DocumentAsset | None, page_number: int
) -> StructureResponse:
    return build_structure_response(structure, asset, page_number)


def _sanity_context(
    db: Session, structure: ChemicalStructure, asset: DocumentAsset | None
) -> str | None:
    page_text = db.scalar(
        select(DocumentPage.text_content).where(DocumentPage.id == structure.page_id)
    )
    return build_context_text(asset.caption if asset is not None else None, page_text)


@router.post("/parse", response_model=StructureParseResponse)
def parse_smiles(payload: StructureParseRequest) -> StructureParseResponse:
    """Validate a user-pasted SMILES and render its 2D SVG without persisting it."""
    validation = validate_smiles(payload.smiles)
    svg = render_svg(validation.smiles) if validation.valid else None
    return StructureParseResponse(
        smiles=validation.smiles,
        validation_status=validation.status,
        valid=validation.valid,
        canonical_smiles=validation.canonical_smiles,
        isomeric_smiles=validation.isomeric_smiles,
        inchi=validation.inchi,
        inchikey=validation.inchikey,
        molecular_formula=validation.molecular_formula,
        molecular_weight=(
            float(validation.molecular_weight)
            if validation.molecular_weight is not None
            else None
        ),
        warnings=validation.warnings,
        rdkit_version=rdkit_version(),
        svg=svg,
    )


@router.get("/{structure_id}", response_model=StructureResponse)
def get_structure(
    structure_id: uuid.UUID, db: DbSession, user_id: CurrentUserId
) -> StructureResponse:
    structure, asset, page_number = _get_owned_structure(db, user_id, structure_id)
    return _response(structure, asset, page_number)


@router.post("/{structure_id}/validate", response_model=StructureResponse)
def validate_structure(
    structure_id: uuid.UUID, db: DbSession, user_id: CurrentUserId
) -> StructureResponse:
    structure, asset, page_number = _get_owned_structure(db, user_id, structure_id)
    revalidate_structure(structure, context_text=_sanity_context(db, structure, asset))
    db.commit()
    db.refresh(structure)
    return _response(structure, asset, page_number)


@router.patch("/{structure_id}", response_model=StructureResponse)
def correct_structure(
    structure_id: uuid.UUID,
    payload: StructurePatchRequest,
    db: DbSession,
    user_id: CurrentUserId,
) -> StructureResponse:
    structure, asset, page_number = _get_owned_structure(db, user_id, structure_id)
    try:
        correct_structure_smiles(
            structure,
            smiles=payload.smiles,
            note=payload.note,
            context_text=_sanity_context(db, structure, asset),
        )
    except StructureValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from None
    db.commit()
    db.refresh(structure)
    return _response(structure, asset, page_number)


@router.get("/{structure_id}/image")
def get_structure_image(
    structure_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
    width: int = Query(default=260, ge=120, le=800),
    height: int = Query(default=200, ge=120, le=800),
) -> Response:
    structure, _asset, _page_number = _get_owned_structure(db, user_id, structure_id)
    smiles = effective_smiles(structure)
    svg = render_svg(smiles, width=width, height=height)
    if svg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Structure image is not available."
        )
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            # Defence in depth: the SVG is generated by RDKit and rendered via <img>,
            # but block scripts/external fetches if it is ever opened directly.
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )
