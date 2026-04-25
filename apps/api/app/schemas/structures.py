"""Pydantic schemas for structure-related responses (currently embedded in target detail)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class StructureSummary(BaseModel):
    """Minimal projection of a Structure row used by the structure picker."""

    model_config = ConfigDict(frozen=True)

    pdb_id: str
    source: str  # "rcsb" | "alphafold"
    resolution: float | None = None
    has_ligand: bool = False
    ligand_ids: list[str] = Field(default_factory=list)
    label: str
