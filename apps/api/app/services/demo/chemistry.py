"""Deterministic CPU chemistry for the demo tabs.

Everything in this module is exact, reproducible and GPU-free: formula parsing,
adduct m/z, RDKit descriptors, PAINS/Brenk/NIH substructure alerts and Tanimoto
similarity. It is the half of the platform that never needs a model and never
needs an excuse.

Why this matters for the demo: Tab 2's PAINS verdict and Tab 1's m/z values are
computed here, so they are *facts about the structures* rather than predictions.
When an expert asks "is that catechol alert real or did a model guess it?", the
answer is that RDKit matched a published SMARTS pattern.
"""

from __future__ import annotations

import re
from functools import lru_cache

from rdkit import Chem, RDLogger
from rdkit.Chem import QED, Descriptors, rdMolDescriptors
from rdkit.Chem.FilterCatalog import FilterCatalog, FilterCatalogParams
from rdkit.DataStructs import BulkTanimotoSimilarity

from ...schemas.demo import AlertSeverity, PhysChem, StructuralAlert

# RDKit is loud about every sanitisation detail; we handle failures explicitly.
RDLogger.DisableLog("rdApp.*")

# Mass of an electron (Da). Ion m/z is not "molecule + atom": a cation lost an
# electron. At 5 ppm tolerance on a 300 Da molecule (1.5 mDa) the electron's
# 0.55 mDa is a third of the window, so it is not optional.
ELECTRON_MASS = 0.000548580

_FORMULA_TOKEN = re.compile(r"([A-Z][a-z]?)(\d*)")


class ChemistryError(ValueError):
    """Raised when a structure or formula cannot be interpreted."""


# ---------------------------------------------------------------------------
# Formulas and adducts
# ---------------------------------------------------------------------------


def parse_formula(formula: str) -> dict[str, int]:
    """``'C15H20O4'`` -> ``{'C': 15, 'H': 20, 'O': 4}``.

    Deliberately strict: no nested parentheses, no hydrates, no charges. The
    demo's formulas are flat, and silently accepting ``C15H20O4.H2O`` would put
    an 18 Da error on a 5 ppm axis.
    """
    cleaned = formula.strip()
    if not cleaned or not re.fullmatch(r"(?:[A-Z][a-z]?\d*)+", cleaned):
        raise ChemistryError(f"not a flat molecular formula: {formula!r}")

    counts: dict[str, int] = {}
    for element, digits in _FORMULA_TOKEN.findall(cleaned):
        if not element:
            continue
        counts[element] = counts.get(element, 0) + (int(digits) if digits else 1)
    if not counts:
        raise ChemistryError(f"no elements found in {formula!r}")
    return counts


@lru_cache(maxsize=512)
def monoisotopic_mass(formula: str) -> float:
    """Monoisotopic (exact) neutral mass in Da, from RDKit's periodic table."""
    table = Chem.GetPeriodicTable()
    total = 0.0
    for element, count in parse_formula(formula).items():
        try:
            total += table.GetMostCommonIsotopeMass(element) * count
        except RuntimeError as exc:  # unknown element symbol
            raise ChemistryError(f"unknown element {element!r} in {formula!r}") from exc
    return total


# Adduct = (mass delta of the attached/removed species, charge sign).
# Deltas are neutral-species masses; the electron correction is applied from
# ``ELECTRON_MASS`` so the arithmetic stays visible rather than baked in.
_ADDUCTS: dict[str, tuple[str, int]] = {
    "[M+H]+": ("H", +1),
    "[M+Na]+": ("Na", +1),
    "[M+K]+": ("K", +1),
    "[M+NH4]+": ("NH4", +1),
    "[M-H]-": ("H", -1),
}


def mz_for_adduct(neutral_mass: float, adduct: str) -> float:
    """Observed m/z for a singly charged adduct of ``neutral_mass``."""
    try:
        species, sign = _ADDUCTS[adduct]
    except KeyError as exc:
        raise ChemistryError(
            f"unsupported adduct {adduct!r}; known: {sorted(_ADDUCTS)}"
        ) from exc

    delta = monoisotopic_mass(species)
    if sign > 0:
        # Gained a species, lost an electron.
        return neutral_mass + delta - ELECTRON_MASS
    # Lost a proton: removed the species' mass, gained an electron.
    return neutral_mass - delta + ELECTRON_MASS


def mass_error_ppm(observed_mz: float, theoretical_mz: float) -> float:
    """Signed mass error in parts per million."""
    if theoretical_mz <= 0:
        raise ChemistryError("theoretical m/z must be positive")
    return (observed_mz - theoretical_mz) / theoretical_mz * 1e6


# ---------------------------------------------------------------------------
# Structures
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1024)
def _mol(smiles: str) -> Chem.Mol:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ChemistryError(f"RDKit could not parse SMILES: {smiles!r}")
    return mol


def canonical_smiles(smiles: str) -> str:
    return Chem.MolToSmiles(_mol(smiles))


def molecular_formula(smiles: str) -> str:
    return rdMolDescriptors.CalcMolFormula(_mol(smiles))


def heavy_atom_count(smiles: str) -> int:
    return _mol(smiles).GetNumHeavyAtoms()


def describe(smiles: str) -> PhysChem:
    """RDKit descriptor block for Tab 2."""
    mol = _mol(smiles)
    mw = Descriptors.MolWt(mol)
    logp = Descriptors.MolLogP(mol)
    hbd = Descriptors.NumHDonors(mol)
    hba = Descriptors.NumHAcceptors(mol)

    violations = sum(
        [mw > 500.0, logp > 5.0, hbd > 5, hba > 10]
    )

    return PhysChem(
        molecular_weight=round(mw, 2),
        heavy_atoms=mol.GetNumHeavyAtoms(),
        logp=round(logp, 2),
        tpsa=round(Descriptors.TPSA(mol), 2),
        hbd=hbd,
        hba=hba,
        rotatable_bonds=Descriptors.NumRotatableBonds(mol),
        aromatic_rings=rdMolDescriptors.CalcNumAromaticRings(mol),
        qed=round(QED.qed(mol), 3),
        molecular_formula=rdMolDescriptors.CalcMolFormula(mol),
        lipinski_violations=violations,
    )


# ---------------------------------------------------------------------------
# Substructure alerts (PAINS / Brenk / NIH)
# ---------------------------------------------------------------------------

# Catalogue -> (label, severity). PAINS hits are critical because they predict a
# *false* assay result, which is worse than a true negative: it spends animal
# studies. Brenk and NIH are advisory - they flag chemistry you would rather not
# develop, not chemistry that lies to you.
_CATALOG_SPEC: tuple[tuple[FilterCatalogParams.FilterCatalogs, str, AlertSeverity], ...] = (
    (FilterCatalogParams.FilterCatalogs.PAINS_A, "PAINS_A", AlertSeverity.CRITICAL),
    (FilterCatalogParams.FilterCatalogs.PAINS_B, "PAINS_B", AlertSeverity.CRITICAL),
    (FilterCatalogParams.FilterCatalogs.PAINS_C, "PAINS_C", AlertSeverity.WARNING),
    (FilterCatalogParams.FilterCatalogs.BRENK, "BRENK", AlertSeverity.WARNING),
    (FilterCatalogParams.FilterCatalogs.NIH, "NIH", AlertSeverity.INFO),
)


@lru_cache(maxsize=1)
def _catalogs() -> tuple[tuple[str, AlertSeverity, FilterCatalog], ...]:
    """Build one FilterCatalog per rule set, once per process.

    Catalogs are built lazily and cached because constructing all five takes
    ~200 ms - acceptable at startup, not acceptable per request on a stage.
    """
    built = []
    for catalog_id, label, severity in _CATALOG_SPEC:
        params = FilterCatalogParams()
        params.AddCatalog(catalog_id)
        built.append((label, severity, FilterCatalog(params)))
    return tuple(built)


def structural_alerts(smiles: str) -> list[StructuralAlert]:
    """Every PAINS/Brenk/NIH substructure this molecule contains."""
    mol = _mol(smiles)
    alerts: list[StructuralAlert] = []

    for label, severity, catalog in _catalogs():
        for entry in catalog.GetMatches(mol):
            atom_indices: list[int] = []
            for match in entry.GetFilterMatches(mol):
                atom_indices.extend(int(pair[1]) for pair in match.atomPairs)

            # FilterCatalogEntry exposes GetProp/GetPropList but no HasProp, so
            # membership has to be checked against the list.
            props = set(entry.GetPropList())
            description = entry.GetProp("Scope") if "Scope" in props else None

            alerts.append(
                StructuralAlert(
                    catalog=label,
                    alert_name=entry.GetDescription(),
                    description=description,
                    severity=severity,
                    matched_atom_indices=sorted(set(atom_indices)),
                )
            )

    return alerts


# ---------------------------------------------------------------------------
# Similarity / applicability domain
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1024)
def _fingerprint(smiles: str):
    from rdkit.Chem import rdFingerprintGenerator

    generator = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
    return generator.GetFingerprint(_mol(smiles))


def max_tanimoto(smiles: str, reference_smiles: tuple[str, ...]) -> tuple[float, str | None]:
    """Highest Morgan/Tanimoto similarity to a reference set.

    Returns ``(similarity, nearest_smiles)``. An empty reference set returns
    ``(0.0, None)`` - which the ADMET service must read as "no applicability
    domain established", never as "dissimilar".
    """
    if not reference_smiles:
        return 0.0, None

    query = _fingerprint(smiles)
    refs = [_fingerprint(s) for s in reference_smiles]
    scores = BulkTanimotoSimilarity(query, refs)
    best = max(range(len(scores)), key=scores.__getitem__)
    return round(float(scores[best]), 3), reference_smiles[best]
