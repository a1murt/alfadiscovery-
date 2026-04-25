"""Binding-site geometry from a co-crystal PDB.

DiffDock-L runs blind, so this is metadata only — but the centroid + bounding
box are exactly what AutoDock Vina / GNINA's box-mode rescoring need, so we
expose it for downstream consumers.
"""

from __future__ import annotations

from io import StringIO

import numpy as np
from Bio.PDB import PDBParser
from Bio.PDB.Atom import Atom
from pydantic import BaseModel, ConfigDict, Field


class BindingSite(BaseModel):
    """Centroid + axis-aligned bounding box (Å) of the native ligand."""

    model_config = ConfigDict(frozen=True)

    ligand_id: str
    chain_id: str | None = None
    res_seq: int | None = None
    n_atoms: int
    centroid: tuple[float, float, float]
    box_min: tuple[float, float, float]
    box_max: tuple[float, float, float]
    box_size: tuple[float, float, float]
    padding: float = Field(default=5.0, description="Padding (Å) added on each side")


def _ligand_atoms(structure: object, ligand_id: str) -> list[tuple[Atom, str | None, int]]:
    """Yield (atom, chain_id, res_seq) for every atom of the named HETATM residue."""
    hits: list[tuple[Atom, str | None, int]] = []
    target = ligand_id.strip().upper()
    for model in structure:  # type: ignore[attr-defined]
        for chain in model:
            for residue in chain:
                hetflag, resseq, _ = residue.id
                if not hetflag.startswith("H_"):
                    continue
                if residue.get_resname().strip().upper() != target:
                    continue
                for atom in residue:
                    hits.append((atom, chain.id, resseq))
    return hits


def extract_binding_site_from_cocrystal(
    pdb_bytes: bytes,
    native_ligand_id: str,
    *,
    padding: float = 5.0,
) -> BindingSite:
    """Locate ``native_ligand_id`` in the PDB and compute its centroid + box.

    Picks the *first* occurrence of the residue name (multimeric assemblies
    often repeat the same ligand across chains; downstream callers can rerun
    with a chain filter if they care).
    """
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("input", StringIO(pdb_bytes.decode("utf-8", errors="replace")))

    atoms_meta = _ligand_atoms(structure, native_ligand_id)
    if not atoms_meta:
        raise ValueError(f"ligand {native_ligand_id!r} not found in PDB HETATM records")

    chain_id = atoms_meta[0][1]
    res_seq = atoms_meta[0][2]
    # Restrict to the first matching residue copy to get a sensible single box.
    first_atoms = [a for a, c, r in atoms_meta if c == chain_id and r == res_seq]

    coords = np.array([a.coord for a in first_atoms], dtype=float)
    centroid = coords.mean(axis=0)
    raw_min = coords.min(axis=0)
    raw_max = coords.max(axis=0)
    box_min = raw_min - padding
    box_max = raw_max + padding
    box_size = box_max - box_min

    return BindingSite(
        ligand_id=native_ligand_id.upper(),
        chain_id=chain_id,
        res_seq=int(res_seq),
        n_atoms=len(first_atoms),
        centroid=tuple(float(x) for x in centroid),  # type: ignore[arg-type]
        box_min=tuple(float(x) for x in box_min),  # type: ignore[arg-type]
        box_max=tuple(float(x) for x in box_max),  # type: ignore[arg-type]
        box_size=tuple(float(x) for x in box_size),  # type: ignore[arg-type]
        padding=padding,
    )
