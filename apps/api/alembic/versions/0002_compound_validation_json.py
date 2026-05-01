"""add compounds.validation_json for ToolUniverse / ADMET predictions

Revision ID: 0002_compound_validation_json
Revises: 0001_initial
Create Date: 2026-05-01

ADMET predictions are deterministic per canonical SMILES — caching them on
the compounds row means a target gets validated once and reused across
every screen that includes it.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_compound_validation_json"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # JSONB on Postgres, JSON on SQLite — sa.JSON picks the right one.
    op.add_column(
        "compounds",
        sa.Column("validation_json", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("compounds", "validation_json")
