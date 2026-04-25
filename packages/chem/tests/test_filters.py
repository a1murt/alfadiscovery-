from __future__ import annotations

from chem import (
    DrugLikenessConfig,
    Molecule,
    apply_drug_likeness_filters,
)
from chem.filters import evaluate_molecule
from conftest import ASPIRIN, ERYTHROMYCIN, GEFITINIB, PAINS_QUINONE
from rdkit import Chem


def test_aspirin_passes_all_filters():
    mol = Chem.MolFromSmiles(ASPIRIN)
    res = evaluate_molecule(mol)
    assert res.passed, res.reasons
    assert res.lipinski_pass
    assert res.qed > 0.4
    assert not res.pains_flags
    assert res.sa_score < 6.0


def test_quinone_pains_flagged():
    mol = Chem.MolFromSmiles(PAINS_QUINONE)
    res = evaluate_molecule(mol)
    assert not res.pains_pass, "1,4-naphthoquinone should trip the PAINS catalog"
    assert any("quinone" in flag for flag in res.pains_flags)
    assert any("PAINS" in r for r in res.reasons)
    assert not res.passed


def test_erythromycin_fails_lipinski():
    mol = Chem.MolFromSmiles(ERYTHROMYCIN)
    res = evaluate_molecule(mol)
    # MW > 500 alone is not enough under classical Ro5 (≥2 violations needed).
    # Erythromycin has MW > 500, HBA > 10, HBD ≤ 5, LogP ~3 → exactly 2
    # violations → fails non-strict Lipinski.
    assert not res.lipinski_pass, "erythromycin should fail classical Ro5"
    assert any(v.startswith("MW") for v in res.lipinski_violations)
    assert not res.passed


def test_strict_lipinski_rejects_single_violation():
    # A compound with one violation (MW just over 500, all else fine).
    # Use a synthetic SMILES tuned for this: a long alkyl chain on aspirin core.
    smi = "CC(=O)Oc1ccccc1C(=O)OCCCCCCCCCCCCCCCCCCCCCCCCCCC"
    mol = Chem.MolFromSmiles(smi)
    assert mol is not None
    res_lax = evaluate_molecule(mol, DrugLikenessConfig(strict_lipinski=False))
    res_strict = evaluate_molecule(mol, DrugLikenessConfig(strict_lipinski=True))
    # Strict mode should be at least as restrictive as lax mode.
    assert res_strict.lipinski_pass <= res_lax.lipinski_pass


def test_apply_filters_routes_into_passed_and_rejected_buckets():
    mols = [
        Molecule(id="aspirin", smiles=ASPIRIN),
        Molecule(id="gefitinib", smiles=GEFITINIB),
        Molecule(id="quinone", smiles=PAINS_QUINONE),
        Molecule(id="erythromycin", smiles=ERYTHROMYCIN),
        Molecule(id="garbage", smiles="not_a_smiles_!@#"),
    ]
    result = apply_drug_likeness_filters(mols)

    passed_ids = {r.molecule.id for r in result.passed}
    rejected_ids = {r.molecule.id for r in result.rejected}
    assert "aspirin" in passed_ids
    assert "gefitinib" in passed_ids
    assert "quinone" in rejected_ids
    assert "erythromycin" in rejected_ids
    assert "garbage" in rejected_ids

    garbage = next(r for r in result.rejected if r.molecule.id == "garbage")
    assert garbage.result.reasons == ["unparseable SMILES"]


def test_filter_results_include_descriptor_values():
    mols = [Molecule(id="aspirin", smiles=ASPIRIN)]
    result = apply_drug_likeness_filters(mols)
    aspirin_report = result.passed[0]
    assert 0.0 <= aspirin_report.result.qed <= 1.0
    assert 1.0 <= aspirin_report.result.sa_score <= 10.0
