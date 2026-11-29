"""document enrichment marker

Revision ID: d4f1c8a92b70
Revises: bc62759d5993
Create Date: 2026-11-29

Tracks the document version whose knowledge-graph enrichment finished, so the
API can distinguish "still enriching" from "nothing linked".
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "d4f1c8a92b70"
down_revision: str | None = "bc62759d5993"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("enriched_version", sa.Integer(), nullable=True))
    op.execute("UPDATE documents SET enriched_version = version")


def downgrade() -> None:
    op.drop_column("documents", "enriched_version")
