"""Pydantic schemas for /v1/screens/* endpoints."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..db.models import ScreenStatus


class ExportFormat(str, enum.Enum):
    csv = "csv"
    sdf = "sdf"
    pdb = "pdb"
    pdf = "pdf"


class ScreenCreateRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    uniprot_accession: str = Field(min_length=1, max_length=16)
    selected_structure_id: str | None = Field(default=None, max_length=16)
    max_compounds: int = Field(default=50, ge=10, le=200)
    # Free-form overrides — schema kept loose since pipeline knobs evolve quickly.
    config: dict | None = None


class ScreenCreateResponse(BaseModel):
    request_id: str
    screen_id: uuid.UUID
    status: ScreenStatus


class ScreenProgress(BaseModel):
    """Per-step counters surfaced to the UI's progress stepper."""

    model_config = ConfigDict(frozen=True)

    compounds_total: int = 0
    compounds_processed: int = 0
    compounds_passed_filters: int = 0
    cache_hits: int = 0
    eta_seconds: int | None = None


class ScreenStatusResponse(BaseModel):
    request_id: str
    screen_id: uuid.UUID
    uniprot_accession: str
    selected_structure_id: str | None
    status: ScreenStatus
    progress: ScreenProgress
    created_at: datetime
    completed_at: datetime | None
    error_message: str | None = None


class CompoundOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    chembl_id: str
    canonical_smiles: str
    mw: float | None = None
    qed: float | None = None
    sa_score: float | None = None
    lipinski_pass: bool | None = None
    pains_flags: list[str] = Field(default_factory=list)
    known_ic50_nm: float | None = None
    known_source: str | None = None
    # Raw ToolUniverse / ADMET-AI predictions cached on the compound row.
    # ``None`` means validation hasn't run yet (or failed for this compound);
    # the UI shows a `—` rather than fabricating a value.
    validation: dict[str, Any] | None = None


class PoseOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    pose_id: uuid.UUID
    rank: int
    diffdock_confidence: float | None
    gnina_cnn_affinity: float | None
    gnina_cnn_score: float | None
    pose_sdf_ref: str
    # Echoed inline when available so the UI can render without a second fetch.
    pose_sdf: str | None = None


class ResultRow(BaseModel):
    """One row in the results table — compound metadata + its top-ranked pose."""

    model_config = ConfigDict(frozen=True)

    compound: CompoundOut
    top_pose: PoseOut
    additional_poses: list[PoseOut] = Field(default_factory=list)


class ScreenResultsResponse(BaseModel):
    request_id: str
    screen_id: uuid.UUID
    status: ScreenStatus
    rows: list[ResultRow]


class ScreenSummary(BaseModel):
    """Compact projection used by GET /v1/screens (history page)."""

    model_config = ConfigDict(frozen=True)

    screen_id: uuid.UUID
    uniprot_accession: str
    status: ScreenStatus
    created_at: datetime
    completed_at: datetime | None = None
    compounds_total: int = 0


class ScreenListResponse(BaseModel):
    request_id: str
    screens: list[ScreenSummary]
