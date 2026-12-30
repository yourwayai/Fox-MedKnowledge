"""chemical structure user corrections

Revision ID: 0003_structure_corrections
Revises: 0002_rag_provider_fields
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_structure_corrections"
down_revision: str | Sequence[str] | None = "0002_rag_provider_fields"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("chemical_structures") as batch:
        batch.add_column(sa.Column("corrected_smiles", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("chemical_structures") as batch:
        batch.drop_column("corrected_smiles")
