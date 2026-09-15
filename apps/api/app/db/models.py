"""SQLAlchemy ORM models for the dockbench data plane.

All types are portable between Postgres (production) and SQLite (tests):

* ``Uuid`` — stored as native ``uuid`` on Postgres, as ``CHAR(32)`` on SQLite.
* ``JSON``  — stored as ``JSONB`` on Postgres (via the dialect-specific compiler
  in alembic migrations) and as ``JSON1``-backed text on SQLite.

Postgres-specific niceties (``ARRAY``, GIN indexes) live in the alembic
migration, not in the model — that way the model can power create_all in tests
without a Postgres connection while production migrations get the real types.
"""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class StructureSource(str, enum.Enum):
    rcsb = "rcsb"
    alphafold = "alphafold"


class ScreenStatus(str, enum.Enum):
    queued = "queued"
    resolving = "resolving"
    fetching = "fetching"
    prepping = "prepping"
    docking = "docking"
    rescoring = "rescoring"
    # Post-rescoring ADMET / drug-likeness check via ToolUniverse. Always
    # transitional — the pipeline either reaches `done` after it finishes
    # or `failed` on a fatal error. Validation failures alone (missing
    # ADMET predictions for individual compounds) are non-fatal and don't
    # block the transition.
    validating = "validating"
    done = "done"
    failed = "failed"


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


class Target(Base):
    __tablename__ = "targets"

    uniprot_accession: Mapped[str] = mapped_column(String(16), primary_key=True)
    gene_name: Mapped[str | None] = mapped_column(String(64), index=True)
    organism: Mapped[str | None] = mapped_column(String(128))
    protein_name: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    structures: Mapped[list[Structure]] = relationship(
        back_populates="target", cascade="all, delete-orphan"
    )
    screens: Mapped[list[Screen]] = relationship(back_populates="target")


class Structure(Base):
    __tablename__ = "structures"

    pdb_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    uniprot_accession: Mapped[str] = mapped_column(
        ForeignKey("targets.uniprot_accession", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resolution: Mapped[float | None] = mapped_column(Float)
    has_ligand: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Stored as JSON array of strings (e.g. ["AQ4", "ATP"]) for portability.
    ligand_ids: Mapped[list[str] | None] = mapped_column(JSON, default=list)
    source: Mapped[StructureSource] = mapped_column(
        Enum(StructureSource, name="structure_source"), nullable=False, index=True
    )
    metadata_json: Mapped[dict | None] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    target: Mapped[Target] = relationship(back_populates="structures")
    screens: Mapped[list[Screen]] = relationship(back_populates="selected_structure")


class Compound(Base):
    __tablename__ = "compounds"

    chembl_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    canonical_smiles: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    mw: Mapped[float | None] = mapped_column(Float)
    qed: Mapped[float | None] = mapped_column(Float)
    sa_score: Mapped[float | None] = mapped_column(Float)
    lipinski_pass: Mapped[bool | None] = mapped_column(Boolean)
    pains_flags: Mapped[list[str] | None] = mapped_column(JSON, default=list)
    descriptors: Mapped[dict | None] = mapped_column(JSON, default=dict)
    # ToolUniverse / ADMET-AI predictions cached per (canonical SMILES). The
    # column is populated by the screen worker's post-rescoring validation
    # phase and read back into the results UI. Shape:
    #   {
    #     "physchem": {<from ADMETAI_predict_physicochemical_properties>},
    #     "toxicity": {<from ADMETAI_predict_toxicity>},
    #     "tool_universe_version": "x.y.z",
    #     "computed_at": "2026-04-30T19:54:23Z",
    #   }
    # Null means validation hasn't been attempted yet (fresh compounds in
    # screens that finished before this column existed, or any run with
    # ENABLE_VALIDATION=false).
    validation_json: Mapped[dict | None] = mapped_column(JSON, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    screen_links: Mapped[list[ScreenCompound]] = relationship(
        back_populates="compound", cascade="all, delete-orphan"
    )


class Screen(Base):
    __tablename__ = "screens"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    uniprot_accession: Mapped[str] = mapped_column(
        ForeignKey("targets.uniprot_accession", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    selected_structure_id: Mapped[str | None] = mapped_column(
        ForeignKey("structures.pdb_id", ondelete="SET NULL")
    )
    status: Mapped[ScreenStatus] = mapped_column(
        Enum(ScreenStatus, name="screen_status"),
        default=ScreenStatus.queued,
        nullable=False,
        index=True,
    )
    config_json: Mapped[dict | None] = mapped_column(JSON, default=dict)
    progress_json: Mapped[dict | None] = mapped_column(JSON, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    target: Mapped[Target] = relationship(back_populates="screens")
    selected_structure: Mapped[Structure | None] = relationship(back_populates="screens")
    compounds: Mapped[list[ScreenCompound]] = relationship(
        back_populates="screen", cascade="all, delete-orphan"
    )
    poses: Mapped[list[Pose]] = relationship(
        back_populates="screen", cascade="all, delete-orphan"
    )


class ScreenCompound(Base):
    __tablename__ = "screen_compounds"

    screen_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("screens.id", ondelete="CASCADE"), primary_key=True
    )
    compound_id: Mapped[str] = mapped_column(
        ForeignKey("compounds.chembl_id", ondelete="CASCADE"), primary_key=True
    )
    known_ic50_nm: Mapped[float | None] = mapped_column(Float)
    known_source: Mapped[str | None] = mapped_column(String(64))

    screen: Mapped[Screen] = relationship(back_populates="compounds")
    compound: Mapped[Compound] = relationship(back_populates="screen_links")


class Pose(Base):
    __tablename__ = "poses"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    screen_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("screens.id", ondelete="CASCADE"), nullable=False, index=True
    )
    compound_id: Mapped[str] = mapped_column(
        ForeignKey("compounds.chembl_id", ondelete="CASCADE"), nullable=False, index=True
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    diffdock_confidence: Mapped[float | None] = mapped_column(Float)
    gnina_cnn_affinity: Mapped[float | None] = mapped_column(Float)
    gnina_cnn_score: Mapped[float | None] = mapped_column(Float)
    vina_affinity_kcal_mol: Mapped[float | None] = mapped_column(Float)
    # S3 reference, of the form ``s3://bucket/screens/{screen_id}/{pose_id}.sdf``.
    pose_sdf_ref: Mapped[str] = mapped_column(Text, nullable=False)
    # The pose SDF text is also stored inline for cheap retrieval / mocking. Set
    # to NULL once the pose has been offloaded to long-term S3 storage.
    pose_sdf_inline: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    screen: Mapped[Screen] = relationship(back_populates="poses")
    compound: Mapped[Compound] = relationship()


class Cache(Base):
    """Dedup cache. ``hash = sha256(canonical_smiles || pdb_id || pipeline_version)``.

    ``result_ref`` stores a reference to a previously-computed pose set so we can
    short-circuit Modal calls when the same (compound, structure) pair recurs.
    """

    __tablename__ = "cache"

    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    result_ref: Mapped[str] = mapped_column(Text, nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
