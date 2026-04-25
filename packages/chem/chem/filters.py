"""Drug-likeness filters: Lipinski Ro5, QED, PAINS, SA score.

All checks are deterministic and depend only on 2D structure. The PAINS
catalogs are loaded once and cached.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import BaseModel, ConfigDict, Field
from rdkit.Chem import QED, Descriptors, Lipinski, Mol
from rdkit.Chem.FilterCatalog import FilterCatalog, FilterCatalogParams

from ._sa_score import sa_score


class DrugLikenessConfig(BaseModel):
    """Cutoffs for the four drug-likeness filters.

    ``strict_lipinski`` controls whether *any* Ro5 violation rejects (True) or
    only the classical "≥2 violations" form (False).
    """

    model_config = ConfigDict(frozen=True)

    max_mw: float = 500.0
    max_logp: float = 5.0
    max_hbd: int = 5
    max_hba: int = 10
    min_qed: float = 0.4
    max_sa: float = 6.0
    strict_lipinski: bool = False
    enforce_pains: bool = True


class FilterResult(BaseModel):
    lipinski_pass: bool
    lipinski_violations: list[str] = Field(default_factory=list)
    qed_pass: bool
    qed: float
    pains_pass: bool
    pains_flags: list[str] = Field(default_factory=list)
    sa_pass: bool
    sa_score: float
    passed: bool
    reasons: list[str] = Field(default_factory=list)


class Molecule(BaseModel):
    """Lightweight wrapper for batch filtering — opaque ``id`` + canonical SMILES."""

    model_config = ConfigDict(frozen=True)

    id: str
    smiles: str


class FilterReport(BaseModel):
    molecule: Molecule
    result: FilterResult


class FilteredSet(BaseModel):
    passed: list[FilterReport] = Field(default_factory=list)
    rejected: list[FilterReport] = Field(default_factory=list)


@lru_cache(maxsize=1)
def _pains_catalog() -> FilterCatalog:
    params = FilterCatalogParams()
    params.AddCatalog(FilterCatalogParams.FilterCatalogs.PAINS_A)
    params.AddCatalog(FilterCatalogParams.FilterCatalogs.PAINS_B)
    params.AddCatalog(FilterCatalogParams.FilterCatalogs.PAINS_C)
    return FilterCatalog(params)


def _lipinski(mol: Mol, cfg: DrugLikenessConfig) -> tuple[bool, list[str]]:
    mw = Descriptors.MolWt(mol)
    logp = Descriptors.MolLogP(mol)
    hbd = Lipinski.NumHDonors(mol)
    hba = Lipinski.NumHAcceptors(mol)
    violations: list[str] = []
    if mw > cfg.max_mw:
        violations.append(f"MW {mw:.1f} > {cfg.max_mw}")
    if logp > cfg.max_logp:
        violations.append(f"LogP {logp:.2f} > {cfg.max_logp}")
    if hbd > cfg.max_hbd:
        violations.append(f"HBD {hbd} > {cfg.max_hbd}")
    if hba > cfg.max_hba:
        violations.append(f"HBA {hba} > {cfg.max_hba}")
    threshold = 1 if cfg.strict_lipinski else 2
    return len(violations) < threshold, violations


def evaluate_molecule(mol: Mol, cfg: DrugLikenessConfig | None = None) -> FilterResult:
    """Run the four drug-likeness filters against a single RDKit ``Mol``.

    The molecule is consumed unchanged — no implicit Hs are added or stripped,
    so the caller is free to pass either parent or protonated form.
    """
    cfg = cfg or DrugLikenessConfig()

    lip_pass, lip_violations = _lipinski(mol, cfg)
    qed_value = float(QED.qed(mol))
    qed_pass = qed_value >= cfg.min_qed
    matches = _pains_catalog().GetMatches(mol)
    pains_flags = [m.GetDescription() for m in matches]
    pains_pass = (not pains_flags) or (not cfg.enforce_pains)
    sa_value = sa_score(mol)
    sa_pass = sa_value <= cfg.max_sa

    reasons: list[str] = []
    if not lip_pass:
        reasons.append("lipinski: " + "; ".join(lip_violations))
    if not qed_pass:
        reasons.append(f"QED {qed_value:.3f} < {cfg.min_qed}")
    if not pains_pass:
        reasons.append("PAINS: " + ", ".join(pains_flags))
    if not sa_pass:
        reasons.append(f"SA {sa_value:.2f} > {cfg.max_sa}")

    return FilterResult(
        lipinski_pass=lip_pass,
        lipinski_violations=lip_violations,
        qed_pass=qed_pass,
        qed=qed_value,
        pains_pass=pains_pass,
        pains_flags=pains_flags,
        sa_pass=sa_pass,
        sa_score=sa_value,
        passed=lip_pass and qed_pass and pains_pass and sa_pass,
        reasons=reasons,
    )


def apply_drug_likeness_filters(
    molecules: list[Molecule],
    *,
    strict: bool = False,
    config: DrugLikenessConfig | None = None,
) -> FilteredSet:
    """Apply Lipinski, QED, PAINS and SA filters to a batch of molecules.

    ``strict=True`` enables the ``strict_lipinski`` mode (any single violation
    rejects). When ``config`` is supplied it takes precedence over ``strict``.
    Unparseable SMILES are placed in ``rejected`` with reason ``"unparseable``
    ``SMILES"`` so callers never have to handle ``None``.
    """
    if config is None:
        config = DrugLikenessConfig(strict_lipinski=strict)

    from rdkit import Chem

    out = FilteredSet()
    for m in molecules:
        rdmol = Chem.MolFromSmiles(m.smiles)
        if rdmol is None:
            res = FilterResult(
                lipinski_pass=False,
                qed_pass=False,
                qed=0.0,
                pains_pass=False,
                sa_pass=False,
                sa_score=10.0,
                passed=False,
                reasons=["unparseable SMILES"],
            )
            out.rejected.append(FilterReport(molecule=m, result=res))
            continue
        res = evaluate_molecule(rdmol, config)
        report = FilterReport(molecule=m, result=res)
        (out.passed if res.passed else out.rejected).append(report)
    return out
