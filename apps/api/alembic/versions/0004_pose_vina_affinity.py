"""add poses.vina_affinity_kcal_mol

Revision ID: 0004_pose_vina_affinity
Revises: 0003_screen_status_validating
Create Date: 2026-09-15

GNINA's site-directed docking reports the Vina score (kcal/mol) next to the
CNN rescoring. Medicinal chemists read kcal/mol directly, so it is stored
alongside the CNN outputs rather than discarded.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_pose_vina_affinity"
down_revision: str | None = "0003_screen_status_validating"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "poses", sa.Column("vina_affinity_kcal_mol", sa.Float(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("poses", "vina_affinity_kcal_mol")
