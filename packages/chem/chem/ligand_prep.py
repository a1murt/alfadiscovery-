"""Deterministic ligand preparation for docking.

Pipeline (all steps pure on inputs):

1. Parse + canonicalize SMILES with RDKit.
2. Compute descriptors and apply drug-likeness filters; bail out early if
   the molecule fails any *enforced* filter (configurable).
3. Pick a dominant protonation state at pH 7.4 with dimorphite-DL.
4. Embed a single 3D conformer with ETKDGv3 + a fixed seed.
5. Minimise with MMFF94s; fall back to UFF if MMFF parameters are missing.
6. Convert to PDBQT via Meeko (the format DiffDock-L / Vina / GNINA expect).

The result object carries SDF + PDBQT strings and full descriptor + filter
reports — nothing on disk. Failures inside any individual step are surfaced
through ``LigandPrepResult.error`` rather than raising, so batch callers
(screen orchestration) can keep going.
"""

from __future__ import annotations

from io import StringIO

import dimorphite_dl
import structlog
from pydantic import BaseModel, ConfigDict, Field
from rdkit import Chem
from rdkit.Chem import AllChem, Descriptors, Lipinski

from .filters import DrugLikenessConfig, FilterResult, evaluate_molecule

log = structlog.get_logger(__name__)

# Random seed for ETKDGv3 — fixed so the conformer (and therefore the PDBQT) is
# byte-deterministic across machines for the same input SMILES.
ETKDG_SEED = 42
MMFF_MAX_ITERS = 500
UFF_MAX_ITERS = 500


class LigandDescriptors(BaseModel):
    """2D physicochemical descriptors used for filtering and reporting."""

    model_config = ConfigDict(frozen=True)

    mw: float
    logp: float
    tpsa: float
    hbd: int
    hba: int
    rotatable_bonds: int
    qed: float
    sa_score: float
    heavy_atoms: int


class LigandPrepResult(BaseModel):
    """Output of :func:`prepare_ligand`.

    ``passed=False`` means the molecule was rejected at some stage; check
    ``filter_result.reasons`` (drug-likeness rejection) or ``error`` (parse,
    embedding, or PDBQT conversion failure). 3D fields are populated only when
    the full pipeline succeeded.
    """

    canonical_smiles: str | None = None
    protonated_smiles: str | None = None
    descriptors: LigandDescriptors | None = None
    filter_result: FilterResult | None = None
    sdf: str | None = None
    pdbqt: str | None = None
    passed: bool = False
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)


def _canonicalize(smiles: str) -> tuple[Chem.Mol | None, str | None]:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None, None
    # ChEMBL stores many compounds as salts/co-crystals (e.g.
    # ``[Na+].CC(=O)O[-]``). Meeko refuses anything with >1 fragment, and the
    # 3D embedding step also gets confused by detached counterions. Reduce to
    # the principal organic fragment up-front so the rest of the pipeline
    # only ever sees a single connected molecule.
    frags = Chem.GetMolFrags(mol, asMols=True)
    if len(frags) > 1:
        mol = max(frags, key=lambda f: f.GetNumHeavyAtoms())
    return mol, Chem.MolToSmiles(mol, canonical=True)


def _descriptors(mol: Chem.Mol, fr: FilterResult) -> LigandDescriptors:
    return LigandDescriptors(
        mw=Descriptors.MolWt(mol),
        logp=Descriptors.MolLogP(mol),
        tpsa=Descriptors.TPSA(mol),
        hbd=Lipinski.NumHDonors(mol),
        hba=Lipinski.NumHAcceptors(mol),
        rotatable_bonds=Lipinski.NumRotatableBonds(mol),
        qed=fr.qed,
        sa_score=fr.sa_score,
        heavy_atoms=mol.GetNumHeavyAtoms(),
    )


def _pick_dominant_protomer(parent_smiles: str, ph: float) -> tuple[str, list[str]]:
    """Return (chosen_smiles, all_variants).

    dimorphite-DL doesn't rank by population, so we pick the first variant it
    emits — its enumeration order puts the most common form first when a
    tight pH window is given. If something goes wrong we fall back to the
    parent SMILES so we don't lose the molecule entirely.
    """
    try:
        variants = dimorphite_dl.protonate_smiles(
            parent_smiles, ph_min=ph, ph_max=ph, max_variants=8
        )
    except Exception as exc:  # noqa: BLE001 - upstream may raise anything
        log.warning("dimorphite_failed", smiles=parent_smiles, error=str(exc))
        return parent_smiles, [parent_smiles]
    if not variants:
        return parent_smiles, [parent_smiles]
    return variants[0], list(variants)


def _embed_and_minimize(mol: Chem.Mol) -> tuple[Chem.Mol | None, str | None, str | None]:
    """Add Hs, embed one conformer, minimise. Returns (mol_with_3d, ff, error)."""
    mol_h = Chem.AddHs(mol)

    params = AllChem.ETKDGv3()
    params.randomSeed = ETKDG_SEED
    cid = AllChem.EmbedMolecule(mol_h, params)
    if cid < 0:
        # Some flexible / strained systems need extra attempts and bigger box.
        params.useRandomCoords = True
        cid = AllChem.EmbedMolecule(mol_h, params)
    if cid < 0:
        return None, None, "ETKDGv3 embedding failed"

    mmff_props = AllChem.MMFFGetMoleculeProperties(mol_h, mmffVariant="MMFF94s")
    if mmff_props is not None:
        rc = AllChem.MMFFOptimizeMolecule(mol_h, mmffVariant="MMFF94s", maxIters=MMFF_MAX_ITERS)
        if rc in (0, 1):
            return mol_h, "MMFF94s", None

    rc = AllChem.UFFOptimizeMolecule(mol_h, maxIters=UFF_MAX_ITERS)
    if rc in (0, 1):
        return mol_h, "UFF", None
    return mol_h, "UFF (not converged)", None


def _to_sdf(mol: Chem.Mol) -> str:
    sio = StringIO()
    writer = Chem.SDWriter(sio)
    writer.write(mol)
    writer.close()
    return sio.getvalue()


def _largest_fragment(mol: Chem.Mol) -> Chem.Mol:
    """Return the largest-by-heavy-atom-count fragment of ``mol``.

    ChEMBL frequently stores compounds as salts ("[Na+].CC(=O)O[-]") or
    co-crystals; Meeko refuses anything with >1 fragment. We strip down to
    the principal organic fragment before handing off.
    """
    frags = Chem.GetMolFrags(mol, asMols=True)
    if len(frags) <= 1:
        return mol
    return max(frags, key=lambda f: f.GetNumHeavyAtoms())


def _to_pdbqt(mol: Chem.Mol) -> tuple[str | None, str | None]:
    """Return (pdbqt_string, error). Imports Meeko lazily to keep import time low."""
    try:
        from meeko import MoleculePreparation, PDBQTWriterLegacy
    except ImportError as exc:  # pragma: no cover
        return None, f"meeko not available: {exc}"

    # Defensive: even after upstream stripping, some embedded conformers can
    # split into pieces. Send only the largest fragment to Meeko, and catch
    # any unexpected ValueError so a single bad ligand doesn't crash the
    # caller's loop.
    mol = _largest_fragment(mol)
    prep = MoleculePreparation()
    try:
        setups = prep.prepare(mol)
    except Exception as exc:
        return None, f"meeko.prepare failed: {exc}"
    if not setups:
        return None, "Meeko produced no setups"
    pdbqt, ok, err = PDBQTWriterLegacy.write_string(setups[0])
    if not ok:
        return None, f"Meeko PDBQT write failed: {err}"
    return pdbqt, None


def prepare_ligand(
    smiles: str,
    *,
    config: DrugLikenessConfig | None = None,
    enforce_filters: bool = True,
    ph: float = 7.4,
) -> LigandPrepResult:
    """Run the full ligand prep pipeline on a single SMILES string.

    Args:
        smiles: input SMILES (any tautomer/charge state — we re-canonicalize
            and re-protonate).
        config: drug-likeness cutoffs; defaults to V1 spec values.
        enforce_filters: when True (default), molecules failing any enforced
            filter return early with ``passed=False`` and no 3D structure.
        ph: pH for protonation enumeration.
    """
    config = config or DrugLikenessConfig()

    parent, canonical = _canonicalize(smiles)
    if parent is None or canonical is None:
        return LigandPrepResult(error=f"unparseable SMILES: {smiles!r}", passed=False)

    fr = evaluate_molecule(parent, config)
    desc = _descriptors(parent, fr)

    if enforce_filters and not fr.passed:
        return LigandPrepResult(
            canonical_smiles=canonical,
            descriptors=desc,
            filter_result=fr,
            passed=False,
        )

    protomer_smiles, variants = _pick_dominant_protomer(canonical, ph)
    protomer = Chem.MolFromSmiles(protomer_smiles)
    if protomer is None:
        log.warning(
            "protomer_unparseable_fallback_to_parent",
            canonical=canonical,
            protomer=protomer_smiles,
        )
        protomer = parent
        protomer_smiles = canonical

    warnings: list[str] = []
    if len(variants) > 1:
        warnings.append(f"dimorphite produced {len(variants)} variants; using first")

    mol3d, ff, embed_err = _embed_and_minimize(protomer)
    if mol3d is None or embed_err is not None:
        return LigandPrepResult(
            canonical_smiles=canonical,
            protonated_smiles=protomer_smiles,
            descriptors=desc,
            filter_result=fr,
            passed=False,
            error=embed_err or "embedding failed",
            warnings=warnings,
        )
    if ff and "not converged" in ff:
        warnings.append(f"FF minimisation did not converge ({ff})")
    elif ff:
        warnings.append(f"minimised with {ff}")

    sdf = _to_sdf(mol3d)
    pdbqt, pdbqt_err = _to_pdbqt(mol3d)
    if pdbqt is None:
        return LigandPrepResult(
            canonical_smiles=canonical,
            protonated_smiles=protomer_smiles,
            descriptors=desc,
            filter_result=fr,
            sdf=sdf,
            passed=False,
            error=pdbqt_err,
            warnings=warnings,
        )

    return LigandPrepResult(
        canonical_smiles=canonical,
        protonated_smiles=protomer_smiles,
        descriptors=desc,
        filter_result=fr,
        sdf=sdf,
        pdbqt=pdbqt,
        passed=fr.passed,
        warnings=warnings,
    )
