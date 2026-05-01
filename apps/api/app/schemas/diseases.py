"""Schemas for disease-first discovery via Open Targets."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DiseaseSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=200)
    limit: int = Field(default=10, ge=1, le=50)


class DiseaseSearchHit(BaseModel):
    model_config = ConfigDict(frozen=True)

    efo_id: str
    name: str
    description: str | None = None
    therapeutic_areas: list[str] = []


class DiseaseSearchResponse(BaseModel):
    request_id: str
    hits: list[DiseaseSearchHit]


class DiseaseTargetRow(BaseModel):
    """One disease-associated target.

    ``uniprot_accession`` may be ``None`` for non-protein-coding targets;
    those rows are still returned (UI greys them out as "not screenable")
    so users can see Open Targets' full ranking.
    """

    model_config = ConfigDict(frozen=True)

    ensembl_id: str
    approved_symbol: str
    approved_name: str | None = None
    uniprot_accession: str | None = None
    score: float


class DiseaseTargetsResponse(BaseModel):
    request_id: str
    efo_id: str
    disease_name: str | None = None
    total: int
    rows: list[DiseaseTargetRow]
