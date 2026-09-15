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
    # Capped at 100 on the public instance: each compound is ~20 s of shared
    # GPU time.
    max_compounds: int = Field(default=50, ge=10, le=100)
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
    # "known_actives" (default; ChEMBL bioactivity records exist for this target)
    # or "drug_repurposing_fda" (target had no ChEMBL data; FDA-approved drugs
    # were screened against it instead). Surfaces the regime in the UI badge.
    screen_mode: str | None = None
    # Per-stage accounting so the UI can say *why* compounds dropped out.
    compounds_rejected_filters: int = 0
    compounds_prep_failed: int = 0
    compounds_docked: int = 0
    compounds_dock_failed: int = 0
    # Which docking backend produced the scores ("gnina_http" | "modal" |
    # "fake") and where the docking box came from ("native_ligand" |
    # "probe_pose" | "whole_protein"), so results are read in context.
    docking_backend: str | None = None
    site_source: str | None = None
    site_ligand: str | None = None
    receptor_chains: str | None = None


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
    # Measurement behind ``known_ic50_nm``: "IC50", "Ki" or "Kd". The column
    # name predates this — the value is whichever ChEMBL reported.
    activity_type: str | None = None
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
    vina_affinity_kcal_mol: float | None = None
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
