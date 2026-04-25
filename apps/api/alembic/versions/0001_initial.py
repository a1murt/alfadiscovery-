"""initial schema: targets, structures, screens, compounds, screen_compounds, poses, cache

Revision ID: 0001_initial
Revises:
Create Date: 2026-04-22

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Enums declared once and reused so we don't re-CREATE TYPE on every column.
# Using ``postgresql.ENUM`` (not generic ``sa.Enum``) so ``create_type=False``
# is actually honored during ``op.create_table`` — generic ``sa.Enum`` ignores
# the flag and reissues CREATE TYPE on each column reference.
structure_source = postgresql.ENUM(
    "rcsb",
    "alphafold",
    name="structure_source",
    create_type=False,
)
screen_status = postgresql.ENUM(
    "queued",
    "resolving",
    "fetching",
    "prepping",
    "docking",
    "rescoring",
    "done",
    "failed",
    name="screen_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        structure_source.create(bind, checkfirst=True)
        screen_status.create(bind, checkfirst=True)

    op.create_table(
        "targets",
        sa.Column("uniprot_accession", sa.String(16), primary_key=True),
        sa.Column("gene_name", sa.String(64), index=True),
        sa.Column("organism", sa.String(128)),
        sa.Column("protein_name", sa.Text),
        sa.Column("metadata_json", postgresql.JSONB().with_variant(sa.JSON(), "sqlite")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "structures",
        sa.Column("pdb_id", sa.String(16), primary_key=True),
        sa.Column(
            "uniprot_accession",
            sa.String(16),
            sa.ForeignKey("targets.uniprot_accession", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("resolution", sa.Float),
        sa.Column("has_ligand", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("ligand_ids", postgresql.JSONB().with_variant(sa.JSON(), "sqlite")),
        sa.Column("source", structure_source, nullable=False, index=True),
        sa.Column("metadata_json", postgresql.JSONB().with_variant(sa.JSON(), "sqlite")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "compounds",
        sa.Column("chembl_id", sa.String(32), primary_key=True),
        sa.Column("canonical_smiles", sa.Text, nullable=False, index=True),
        sa.Column("mw", sa.Float),
        sa.Column("qed", sa.Float),
        sa.Column("sa_score", sa.Float),
        sa.Column("lipinski_pass", sa.Boolean),
        sa.Column("pains_flags", postgresql.JSONB().with_variant(sa.JSON(), "sqlite")),
        sa.Column("descriptors", postgresql.JSONB().with_variant(sa.JSON(), "sqlite")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "screens",
        sa.Column("id", postgresql.UUID(as_uuid=True).with_variant(sa.Uuid(), "sqlite"), primary_key=True),
        sa.Column(
            "uniprot_accession",
            sa.String(16),
            sa.ForeignKey("targets.uniprot_accession", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "selected_structure_id",
            sa.String(16),
            sa.ForeignKey("structures.pdb_id", ondelete="SET NULL"),
        ),
        sa.Column("status", screen_status, nullable=False, server_default="queued", index=True),
        sa.Column("config_json", postgresql.JSONB().with_variant(sa.JSON(), "sqlite")),
        sa.Column("progress_json", postgresql.JSONB().with_variant(sa.JSON(), "sqlite")),
        sa.Column("error_message", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "screen_compounds",
        sa.Column(
            "screen_id",
            postgresql.UUID(as_uuid=True).with_variant(sa.Uuid(), "sqlite"),
            sa.ForeignKey("screens.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "compound_id",
            sa.String(32),
            sa.ForeignKey("compounds.chembl_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("known_ic50_nm", sa.Float),
        sa.Column("known_source", sa.String(64)),
    )

    op.create_table(
        "poses",
        sa.Column("id", postgresql.UUID(as_uuid=True).with_variant(sa.Uuid(), "sqlite"), primary_key=True),
        sa.Column(
            "screen_id",
            postgresql.UUID(as_uuid=True).with_variant(sa.Uuid(), "sqlite"),
            sa.ForeignKey("screens.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "compound_id",
            sa.String(32),
            sa.ForeignKey("compounds.chembl_id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("rank", sa.Integer, nullable=False),
        sa.Column("diffdock_confidence", sa.Float),
        sa.Column("gnina_cnn_affinity", sa.Float),
        sa.Column("gnina_cnn_score", sa.Float),
        sa.Column("pose_sdf_ref", sa.Text, nullable=False),
        sa.Column("pose_sdf_inline", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "cache",
        sa.Column("hash", sa.String(64), primary_key=True),
        sa.Column("result_ref", sa.Text, nullable=False),
        sa.Column("pipeline_version", sa.String(32), nullable=False, index=True),
        sa.Column("hit_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("cache")
    op.drop_table("poses")
    op.drop_table("screen_compounds")
    op.drop_table("screens")
    op.drop_table("compounds")
    op.drop_table("structures")
    op.drop_table("targets")
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        screen_status.drop(bind, checkfirst=True)
        structure_source.drop(bind, checkfirst=True)
