from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import json_type, text_array_type


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_user_id_created_at", "user_id", "created_at"),
        Index("ix_documents_sha256", "sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        default="application/pdf",
        server_default="application/pdf",
    )
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(
        String(20), nullable=False, default="unknown", server_default="unknown"
    )
    page_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="uploaded", server_default="uploaded"
    )
    parse_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    pages: Mapped[list[DocumentPage]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    blocks: Mapped[list[DocumentBlock]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    assets: Mapped[list[DocumentAsset]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    structures: Mapped[list[ChemicalStructure]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "page_number", name="uq_document_pages_document_id_page_number"
        ),
        Index("ix_document_pages_document_id", "document_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[float] = mapped_column(Float, nullable=False)
    height: Mapped[float] = mapped_column(Float, nullable=False)
    rendered_image_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_metadata: Mapped[dict] = mapped_column(
        json_type(), nullable=False, default=dict, server_default=text("'{}'")
    )

    document: Mapped[Document] = relationship(back_populates="pages")
    blocks: Mapped[list[DocumentBlock]] = relationship(
        back_populates="page",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    assets: Mapped[list[DocumentAsset]] = relationship(
        back_populates="page",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class DocumentBlock(Base):
    """Text/layout block. bbox follows ADR-0002: [x0, y0, x1, y1] in PDF pt, top-left origin."""

    __tablename__ = "document_blocks"
    __table_args__ = (
        UniqueConstraint(
            "page_id", "block_index", name="uq_document_blocks_page_id_block_index"
        ),
        Index("ix_document_blocks_document_id_page_id", "document_id", "page_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    page_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_pages.id", ondelete="CASCADE"), nullable=False
    )
    block_index: Mapped[int] = mapped_column(Integer, nullable=False)
    block_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="paragraph", server_default="paragraph"
    )
    text_content: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    bbox: Mapped[list[float] | None] = mapped_column(json_type(), nullable=True)
    section_path: Mapped[list[str] | None] = mapped_column(text_array_type(), nullable=True)
    language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    block_metadata: Mapped[dict] = mapped_column(
        "metadata", json_type(), nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    document: Mapped[Document] = relationship(back_populates="blocks")
    page: Mapped[DocumentPage] = relationship(back_populates="blocks")


class DocumentAsset(Base):
    __tablename__ = "document_assets"
    __table_args__ = (
        Index("ix_document_assets_document_id", "document_id"),
        Index("ix_document_assets_page_id", "page_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    page_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_pages.id", ondelete="CASCADE"), nullable=False
    )
    asset_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="image", server_default="image"
    )
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    bbox: Mapped[list[float] | None] = mapped_column(json_type(), nullable=True)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_block_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("document_blocks.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    document: Mapped[Document] = relationship(back_populates="assets")
    page: Mapped[DocumentPage] = relationship(back_populates="assets")
    structures: Mapped[list[ChemicalStructure]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ChemicalStructure(Base):
    __tablename__ = "chemical_structures"
    __table_args__ = (
        Index("ix_chemical_structures_document_id", "document_id"),
        Index("ix_chemical_structures_inchikey", "inchikey"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    page_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_pages.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document_assets.id", ondelete="CASCADE"), nullable=False
    )
    ocsr_engine: Mapped[str] = mapped_column(String(40), nullable=False)
    engine_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    raw_smiles: Mapped[str | None] = mapped_column(Text, nullable=True)
    # User corrections live in a separate field; raw_smiles is never overwritten.
    corrected_smiles: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_smiles: Mapped[str | None] = mapped_column(Text, nullable=True)
    isomeric_smiles: Mapped[str | None] = mapped_column(Text, nullable=True)
    inchi: Mapped[str | None] = mapped_column(Text, nullable=True)
    inchikey: Mapped[str | None] = mapped_column(String(64), nullable=True)
    molecular_formula: Mapped[str | None] = mapped_column(String(120), nullable=True)
    molecular_weight: Mapped[Decimal | None] = mapped_column(Numeric(14, 5), nullable=True)
    validation_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="needs_review", server_default="needs_review"
    )
    validation_details: Mapped[dict] = mapped_column(
        json_type(), nullable=False, default=dict, server_default=text("'{}'")
    )
    user_corrected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    document: Mapped[Document] = relationship(back_populates="structures")
    asset: Mapped[DocumentAsset] = relationship(back_populates="structures")
