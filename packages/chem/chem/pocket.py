"""Binding-pocket detection from a receptor PDB.

Used to build an explicit docking box *before* handing the receptor to a
docking engine. The lab's GNINA service can auto-detect a box itself, but it
derives it from the very HETATM ligand it then leaves in the receptor file —
so the ligand would still occupy the pocket during docking. We do the
detection here instead, strip the receptor with :func:`chem.prepare_receptor`,
and pass the box explicitly.

The heuristic mirrors the service's own: the largest HETATM residue that
isn't a water, ion, buffer, cryoprotectant, sugar or generic co-factor. The
blacklist is kept in sync with ``phytopharm-docking/gnina/grid_extraction.py``.
"""

from __future__ import annotations

from io import StringIO

import numpy as np
from Bio.PDB import PDBParser
from pydantic import BaseModel, ConfigDict

_WATERS = {"HOH", "DOD", "WAT", "H2O", "TIP", "TIP3", "TIP4"}

_IONS = {
    "NA", "K", "MG", "CA", "ZN", "MN", "FE", "FE2", "CL", "BR", "IOD",
    "CU", "CO", "NI", "CD", "HG", "CS", "RB", "LI", "SR", "BA", "MO", "W",
    # Heavy-atom soaks / phasing derivatives
    "PT", "AU", "AG", "PB", "OS", "IR", "RU", "TL", "SM", "GD", "YB", "HO",
    # Unknown atoms / ligands RCSB could not identify
    "UNX", "UNL",
}

_CRYSTAL_ADDITIVES = {
    # Buffers / cryoprotectants / precipitants
    "ACT", "EDO", "GOL", "PEG", "PG4", "PGE", "PE4", "1PE", "2PE", "P33",
    "P6G", "MPD", "DMS", "TRS", "BME", "IPA", "EOH", "MES", "EPE", "HEP",
    "BES",
    # Anions / buffers
    "SO4", "PO4", "FMT", "CIT", "MLI", "TLA", "FLC", "OXL",
    # Sugars: cryoprotectants and N-glycosylation decorations
    "NAG", "BMA", "MAN", "FUC", "GAL", "GLC", "FRU", "SUC", "TRE",
    # Nucleotides and common co-factors — present in the structure, but not
    # the drug-like ligand a screen is aimed at.
    "ATP", "ADP", "GTP", "GDP", "AMP", "UTP", "UDP", "CTP", "CDP",
    "ANP", "ACP", "AGS", "APC", "GNP", "GSP",  # non-hydrolysable ATP/GTP analogs
    "NAD", "NAI", "NAP", "NDP", "FAD", "FMN", "COA", "SAM", "SAH",
    "HEM", "HEC", "HEA", "HEB", "HEO",
    "BTN", "PLP", "TPP", "TYS",
}

#: HETATM residue names that never count as "the bound ligand".
NON_LIGAND_RESNAMES = _WATERS | _IONS | _CRYSTAL_ADDITIVES

#: Minimum heavy atoms for a HETATM residue to be a plausible ligand.
MIN_LIGAND_HEAVY_ATOMS = 6

DEFAULT_PADDING = 6.0
DEFAULT_MIN_SIDE = 18.0
#: Cap for the whole-protein fallback box. Vina-style search slows down
#: roughly with box volume, so an unbounded box on a large multi-domain
#: protein would blow the per-ligand time budget.
MAX_FALLBACK_SIDE = 30.0


class Pocket(BaseModel):
    """A docking box, plus where it came from."""

    model_config = ConfigDict(frozen=True)

    center: tuple[float, float, float]
    size: tuple[float, float, float]
    #: "native_ligand" | "probe_pose" | "whole_protein"
    source: str
    ligand_id: str | None = None
    chain_id: str | None = None
    n_atoms: int | None = None


def _box_from_coords(
    coords: np.ndarray,
    *,
    padding: float = DEFAULT_PADDING,
    min_side: float = DEFAULT_MIN_SIDE,
    max_side: float | None = None,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    center = coords.mean(axis=0)
    span = coords.max(axis=0) - coords.min(axis=0) + 2 * padding
    span = np.maximum(span, min_side)
    if max_side is not None:
        span = np.minimum(span, max_side)
    return (
        tuple(round(float(v), 3) for v in center),  # type: ignore[return-value]
        tuple(round(float(v), 3) for v in span),  # type: ignore[return-value]
    )


def find_native_ligand_pocket(
    pdb_bytes: bytes,
    *,
    min_heavy_atoms: int = MIN_LIGAND_HEAVY_ATOMS,
    padding: float = DEFAULT_PADDING,
) -> Pocket | None:
    """Largest non-blacklisted HETATM residue → docking box. None if absent.

    Only the first model is scanned (RCSB X-ray entries have one; NMR
    ensembles would otherwise multiply the same ligand across models).
    """
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure(
        "receptor", StringIO(pdb_bytes.decode("utf-8", errors="replace"))
    )

    best: tuple[int, str, str, np.ndarray] | None = None
    for model in structure:
        for chain in model:
            for residue in chain:
                hetflag, _, _ = residue.id
                if not hetflag.strip() or not hetflag.startswith("H_"):
                    continue
                resname = residue.get_resname().strip().upper()
                if resname in NON_LIGAND_RESNAMES:
                    continue
                heavy = np.array(
                    [a.coord for a in residue.get_atoms() if a.element != "H"],
                    dtype=float,
                )
                if len(heavy) < min_heavy_atoms:
                    continue
                if best is None or len(heavy) > best[0]:
                    best = (len(heavy), resname, chain.id, heavy)
        break

    if best is None:
        return None

    n_atoms, resname, chain_id, coords = best
    center, size = _box_from_coords(coords, padding=padding)
    return Pocket(
        center=center,
        size=size,
        source="native_ligand",
        ligand_id=resname,
        chain_id=chain_id,
        n_atoms=n_atoms,
    )


def whole_protein_pocket(pdb_bytes: bytes) -> Pocket | None:
    """Last-resort box covering the (capped) protein bounding box."""
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure(
        "receptor", StringIO(pdb_bytes.decode("utf-8", errors="replace"))
    )
    coords = np.array(
        [a.coord for a in structure.get_atoms() if a.element != "H"], dtype=float
    )
    if coords.size == 0:
        return None
    center, size = _box_from_coords(
        coords, padding=2.0, min_side=DEFAULT_MIN_SIDE, max_side=MAX_FALLBACK_SIDE
    )
    return Pocket(center=center, size=size, source="whole_protein")


def pocket_from_pose(sdf_text: str, *, padding: float = DEFAULT_PADDING) -> Pocket | None:
    """Box around a pose returned by a blind docking run (DiffDock probe).

    Parses the molblock atom block directly — the pose comes from an external
    service and may not survive RDKit sanitisation, which we don't need just
    to average coordinates.
    """
    lines = sdf_text.splitlines()
    if len(lines) < 4:
        return None
    try:
        n_atoms = int(lines[3][:3])
    except (ValueError, IndexError):
        return None
    coords: list[list[float]] = []
    for line in lines[4 : 4 + n_atoms]:
        try:
            coords.append([float(line[0:10]), float(line[10:20]), float(line[20:30])])
        except ValueError:
            continue
    if not coords:
        return None
    center, size = _box_from_coords(np.array(coords, dtype=float), padding=padding)
    return Pocket(center=center, size=size, source="probe_pose")
