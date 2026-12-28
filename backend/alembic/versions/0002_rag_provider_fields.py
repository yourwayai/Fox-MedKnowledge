"""provider embedding default + citation ordering

Revision ID: 0002_rag_provider_fields
Revises: 0001_initial_schema
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_rag_provider_fields"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("provider_configs") as batch:
        batch.add_column(
            sa.Column(
                "is_default_embedding",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
    with op.batch_alter_table("message_citations") as batch:
        batch.add_column(
            sa.Column("position", sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    with op.batch_alter_table("message_citations") as batch:
        batch.drop_column("position")
    with op.batch_alter_table("provider_configs") as batch:
        batch.drop_column("is_default_embedding")
