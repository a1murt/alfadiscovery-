"""Deterministic receptor preparation for docking.

Pipeline:

1. Parse the PDB with Biopython.
2. Drop waters (HOH/WAT/H2O), drop generic HETATM (ligands, sugars, buffers);
   retain biologically relevant metal cofactors when ``keep_metals=True``.
3. Keep only the requested chains (or the first chain present if none).
4. Re-emit a cleaned PDB.
5. Hand the cleaned PDB to Meeko's ``Polymer`` pipeline. Meeko matches each
   residue against ``ResidueChemTemplates.create_from_defaults()`` — those
   default templates are the physiological-pH protonation states for the
   standard amino acids — and emits a rigid PDBQT with charges and AutoDock
   atom types ready for Vina/GNINA.

We deliberately *do not* round-trip through OpenBabel for hydrogen placement.
``pybel.OBMol.AddHydrogens`` writes PDB output that loses TER records and
re-orders residues, which makes Meeko reject the file as "interrupted". The
template-based pipeline gives equivalent (and more reproducible) protonation
without that problem.

The ``ph`` argument is currently advisory — Meeko's default templates assume
pH ~7.4, so callers asking for non-standard pHs should be warned the value
isn't applied. We keep the parameter on the signature so the receptor and
ligand prep functions stay symmetric.
"""

from __future__ import annotations

from io import StringIO

import structlog
from Bio.PDB import PDBIO, PDBParser, Select
from Bio.PDB.Atom import DisorderedAtom
from Bio.PDB.Chain import Chain
from Bio.PDB.Residue import Residue
from pydantic import BaseModel, ConfigDict, Field

log = structlog.get_logger(__name__)

WATER_RESNAMES = {"HOH", "WAT", "H2O", "DOD", "TIP", "TIP3", "TIP4"}
METAL_RESNAMES = {
    "ZN", "MG", "MN", "FE", "FE2", "CA", "NA", "K",
    "CO", "CU", "NI", "CD", "HG", "MO", "W",
}
DEFAULT_PH = 7.4


class ChainInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    chain_id: str
    residue_count: int
    has_metals: bool


class ReceptorPrepResult(BaseModel):
    """Output of :func:`prepare_receptor`. ``error`` is set on failure; the
    PDBQT field is populated only when the full pipeline succeeded."""

    cleaned_pdb: str | None = None
    pdbqt: str | None = None
    chains: list[ChainInfo] = Field(default_factory=list)
    residue_count: int = 0
    dropped_water_count: int = 0
    dropped_hetatm_count: int = 0
    valid_monomers: int = 0
    ignored_monomers: int = 0
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)


class _ReceptorSelect(Select):
    """Biopython Select that drops waters/ligands and restricts chains."""

    def __init__(self, keep_chains: set[str], keep_metals: bool) -> None:
        self.keep_chains = keep_chains
        self.keep_metals = keep_metals
        self.dropped_water = 0
        self.dropped_het = 0

    def accept_chain(self, chain: Chain) -> bool:  # type: ignore[override]
        return chain.id in self.keep_chains

    def accept_residue(self, residue: Residue) -> bool:  # type: ignore[override]
        hetflag, _, _ = residue.id
        resname = residue.get_resname().strip().upper()
        if resname in WATER_RESNAMES:
            self.dropped_water += 1
            return False
        if hetflag.startswith("H_"):
            if self.keep_metals and resname in METAL_RESNAMES:
                return True
            self.dropped_het += 1
            return False
        return True

    def accept_atom(self, atom: object) -> bool:  # type: ignore[override]
        if isinstance(atom, DisorderedAtom):
            return True
        altloc = getattr(atom, "altloc", " ")
        return altloc in (" ", "", "A")


def _select_chains(structure: object, requested: list[str] | None) -> set[str]:
    """Resolve which chains to keep — explicit list, or the first chain present."""
    all_chains: list[str] = []
    for model in structure:  # type: ignore[attr-defined]
        for chain in model:
            all_chains.append(chain.id)
    if not all_chains:
        return set()
    if requested is None:
        return {all_chains[0]}
    wanted = {c for c in requested if c in all_chains}
    if not wanted:
        log.warning(
            "no_requested_chains_match_pdb", requested=requested, available=all_chains
        )
        return {all_chains[0]}
    return wanted


def _write_pdb(structure: object, selector: _ReceptorSelect) -> str:
    io = PDBIO()
    io.set_structure(structure)  # type: ignore[arg-type]
    sio = StringIO()
    io.save(sio, selector)
    return sio.getvalue()


def _summarise_chains(
    structure: object, kept: set[str], *, keep_metals: bool
) -> tuple[list[ChainInfo], int]:
    chains: list[ChainInfo] = []
    total = 0
    for model in structure:  # type: ignore[attr-defined]
        for chain in model:
            if chain.id not in kept:
                continue
            residues = list(chain)
            non_water = [
                r for r in residues if r.get_resname().strip().upper() not in WATER_RESNAMES
            ]
            has_metal = keep_metals and any(
                r.get_resname().strip().upper() in METAL_RESNAMES
                and r.id[0].startswith("H_")
                for r in residues
            )
            chains.append(
                ChainInfo(
                    chain_id=chain.id,
                    residue_count=len(non_water),
                    has_metals=has_metal,
                )
            )
            total += len(non_water)
    return chains, total


def _to_pdbqt(cleaned_pdb: str) -> tuple[str | None, int, int, str | None]:
    """Run Meeko's polymer pipeline. Returns (pdbqt, valid, ignored, error)."""
    try:
        from meeko import (
            MoleculePreparation,
            PDBQTWriterLegacy,
            Polymer,
            ResidueChemTemplates,
        )
    except ImportError as exc:  # pragma: no cover
        return None, 0, 0, f"meeko unavailable: {exc}"

    try:
        templates = ResidueChemTemplates.create_from_defaults()
        mk_prep = MoleculePreparation()
        polymer = Polymer.from_pdb_string(
            cleaned_pdb,
            chem_templates=templates,
            mk_prep=mk_prep,
            allow_bad_res=True,
            default_altloc="A",
        )
    except Exception as exc:  # noqa: BLE001 - upstream surfaces many error types
        return None, 0, 0, f"Meeko Polymer.from_pdb_string failed: {exc}"

    valid = len(polymer.get_valid_monomers())
    ignored = len(polymer.get_ignored_monomers())
    out = PDBQTWriterLegacy.write_string_from_polymer(polymer)
    rigid_pdbqt = out[0] if isinstance(out, tuple) else out
    if not rigid_pdbqt:
        return None, valid, ignored, "Meeko produced empty PDBQT"
    return rigid_pdbqt, valid, ignored, None


def prepare_receptor(
    pdb_bytes: bytes,
    keep_chains: list[str] | None = None,
    *,
    keep_metals: bool = True,
    ph: float = DEFAULT_PH,
    to_pdbqt: bool = True,
) -> ReceptorPrepResult:
    """Clean and PDBQT-ify a receptor structure.

    Args:
        pdb_bytes: raw PDB file contents.
        keep_chains: chain IDs to retain; ``None`` keeps the first chain.
        keep_metals: retain biologically relevant metal cofactors instead of
            treating them as generic HETATMs.
        ph: advisory only — Meeko's default templates protonate at physiological
            pH (~7.4). Non-default values raise a warning.
        to_pdbqt: run Meeko to emit a PDBQT. Engines that read PDB directly
            (the lab GNINA service) only need ``cleaned_pdb`` and skip it.
    """
    text = pdb_bytes.decode("utf-8", errors="replace")
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure("input", StringIO(text))

    kept_chains = _select_chains(structure, keep_chains)
    if not kept_chains:
        return ReceptorPrepResult(error="no chains found in PDB")

    selector = _ReceptorSelect(kept_chains, keep_metals)
    cleaned = _write_pdb(structure, selector)
    chains_meta, residue_count = _summarise_chains(structure, kept_chains, keep_metals=keep_metals)

    warnings: list[str] = []
    if abs(ph - DEFAULT_PH) > 0.05:
        warnings.append(
            f"requested pH {ph:.2f} ignored — Meeko default templates protonate at ~7.4"
        )

    if residue_count == 0:
        return ReceptorPrepResult(
            cleaned_pdb=cleaned,
            chains=chains_meta,
            residue_count=0,
            dropped_water_count=selector.dropped_water,
            dropped_hetatm_count=selector.dropped_het,
            error="no protein residues retained after cleanup",
            warnings=warnings,
        )

    if not to_pdbqt:
        return ReceptorPrepResult(
            cleaned_pdb=cleaned,
            chains=chains_meta,
            residue_count=residue_count,
            dropped_water_count=selector.dropped_water,
            dropped_hetatm_count=selector.dropped_het,
            warnings=warnings,
        )

    pdbqt, valid, ignored, pdbqt_err = _to_pdbqt(cleaned)
    if pdbqt_err:
        return ReceptorPrepResult(
            cleaned_pdb=cleaned,
            chains=chains_meta,
            residue_count=residue_count,
            dropped_water_count=selector.dropped_water,
            dropped_hetatm_count=selector.dropped_het,
            valid_monomers=valid,
            ignored_monomers=ignored,
            error=pdbqt_err,
            warnings=warnings,
        )

    if ignored:
        warnings.append(f"{ignored} residue(s) ignored by Meeko (no template match)")

    return ReceptorPrepResult(
        cleaned_pdb=cleaned,
        pdbqt=pdbqt,
        chains=chains_meta,
        residue_count=residue_count,
        dropped_water_count=selector.dropped_water,
        dropped_hetatm_count=selector.dropped_het,
        valid_monomers=valid,
        ignored_monomers=ignored,
        warnings=warnings,
    )
