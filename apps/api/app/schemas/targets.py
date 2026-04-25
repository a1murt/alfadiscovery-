"""Pydantic schemas for /v1/targets/* endpoints."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class TargetSearchRequest(BaseModel):
    """Body of POST /v1/targets/search.

    ``query`` is a free-text gene name, UniProt accession, or protein name —
    we delegate the parsing to ChEMBL/UniProt's own search endpoints.
    """

    model_config = ConfigDict(frozen=True)

    query: str = Field(min_length=1, max_length=128)
    limit: int = Field(default=10, ge=1, le=50)


class TargetSearchHit(BaseModel):
    model_config = ConfigDict(frozen=True)

    uniprot_accession: str
    gene_name: str | None = None
    organism: str | None = None
    protein_name: str | None = None


class TargetSearchResponse(BaseModel):
    request_id: str
    hits: list[TargetSearchHit]


class TargetDetail(BaseModel):
    """Returned by POST /v1/targets/{accession}/resolve.

    Aggregates UniProt metadata + ChEMBL target row + the structures we found.
    Persisted to the ``targets`` table on the way out so subsequent GETs are
    free to be cached at the HTTP layer.
    """

    request_id: str
    uniprot_accession: str
    gene_name: str | None = None
    organism: str | None = None
    protein_name: str | None = None
    chembl_target_id: str | None = None
    sequence_length: int | None = None
    function_text: str | None = None
    diseases: list[str] = Field(default_factory=list)
    pfam_domains: list[str] = Field(default_factory=list)
    structures: list[TargetDetailStructure] = Field(default_factory=list)


class TargetDetailStructure(BaseModel):
    model_config = ConfigDict(frozen=True)

    pdb_id: str
    source: str  # "rcsb" | "alphafold"
    resolution: float | None = None
    has_ligand: bool = False
    ligand_ids: list[str] = Field(default_factory=list)
    label: str  # human-friendly label, e.g. "1M17 — with bound AQ4 (2.6 Å)"


TargetDetail.model_rebuild()
