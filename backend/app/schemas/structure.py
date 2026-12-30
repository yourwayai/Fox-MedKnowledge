"""Chemical structure API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class StructureRevisionResponse(BaseModel):
    smiles: str
    note: str | None = None
    at: str | None = None
    source: str | None = None


class StructureSanityFinding(BaseModel):
    code: str
    severity: str
    message: str


class StructureResponse(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    page_id: uuid.UUID
    page_number: int
    asset_id: uuid.UUID
    bbox: list[float] | None = None
    caption: str | None = None
    ocsr_engine: str
    engine_version: str | None = None
    raw_smiles: str | None = None
    corrected_smiles: str | None = None
    effective_smiles: str | None = None
    canonical_smiles: str | None = None
    isomeric_smiles: str | None = None
    inchi: str | None = None
    inchikey: str | None = None
    molecular_formula: str | None = None
    molecular_weight: float | None = None
    validation_status: str
    warnings: list[str] = Field(default_factory=list)
    sanity_findings: list[StructureSanityFinding] = Field(default_factory=list)
    revisions: list[StructureRevisionResponse] = Field(default_factory=list)
    user_corrected: bool = False
    asset_image_url: str | None = None
    rendered_image_url: str | None = None
    created_at: datetime


class StructureListResponse(BaseModel):
    items: list[StructureResponse]
    total: int


class StructurePatchRequest(BaseModel):
    smiles: str = Field(min_length=1, max_length=2000)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("smiles")
    @classmethod
    def _strip_smiles(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("smiles must not be blank")
        return stripped


class StructureParseRequest(BaseModel):
    smiles: str = Field(min_length=1, max_length=2000)

    @field_validator("smiles")
    @classmethod
    def _strip_smiles(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("smiles must not be blank")
        return stripped


class StructureParseResponse(BaseModel):
    smiles: str
    validation_status: str
    valid: bool
    canonical_smiles: str | None = None
    isomeric_smiles: str | None = None
    inchi: str | None = None
    inchikey: str | None = None
    molecular_formula: str | None = None
    molecular_weight: float | None = None
    warnings: list[str] = Field(default_factory=list)
    rdkit_version: str
    svg: str | None = None
