from __future__ import annotations

from chem import DrugLikenessConfig, prepare_ligand
from conftest import ASPIRIN, ERYTHROMYCIN, GEFITINIB


def test_aspirin_full_pipeline():
    r = prepare_ligand(ASPIRIN)
    assert r.passed, r.error or r.filter_result.reasons
    assert r.canonical_smiles == "CC(=O)Oc1ccccc1C(=O)O"
    assert r.protonated_smiles is not None
    # At pH 7.4 the carboxylic acid should be deprotonated.
    assert "[O-]" in r.protonated_smiles
    assert r.descriptors is not None
    assert 150 < r.descriptors.mw < 200
    assert r.sdf is not None and r.sdf.startswith("\n")  # SDWriter pattern
    assert r.pdbqt is not None and r.pdbqt.startswith("REMARK SMILES")


def test_pipeline_is_deterministic():
    """ETKDGv3 with a fixed seed must produce identical output across calls."""
    r1 = prepare_ligand(ASPIRIN)
    r2 = prepare_ligand(ASPIRIN)
    assert r1.sdf == r2.sdf
    assert r1.pdbqt == r2.pdbqt


def test_gefitinib_passes_and_yields_pdbqt():
    """Integration: known EGFR inhibitor (CHEMBL939) passes drug-likeness."""
    r = prepare_ligand(GEFITINIB)
    assert r.passed, r.error or (r.filter_result.reasons if r.filter_result else None)
    assert r.descriptors is not None
    assert r.descriptors.mw < 500  # gefitinib is well within Ro5
    assert r.descriptors.qed > 0.4
    assert r.pdbqt is not None
    # Sanity: PDBQT atoms should outnumber heavy atoms (because of explicit Hs).
    atom_lines = [line for line in r.pdbqt.splitlines() if line.startswith("ATOM")]
    assert len(atom_lines) >= r.descriptors.heavy_atoms


def test_filters_block_3d_generation_by_default():
    r = prepare_ligand(ERYTHROMYCIN)
    assert not r.passed
    assert r.filter_result is not None and not r.filter_result.passed
    # We bailed early — no 3D structure.
    assert r.sdf is None
    assert r.pdbqt is None


def test_enforce_filters_false_still_produces_3d():
    r = prepare_ligand(ERYTHROMYCIN, enforce_filters=False)
    # Filters still report failure, but we now have a structure.
    assert r.filter_result is not None and not r.filter_result.passed
    assert r.sdf is not None
    assert r.pdbqt is not None


def test_unparseable_smiles_returns_error_not_exception():
    r = prepare_ligand("totally_not_a_smiles_!@#$")
    assert not r.passed
    assert r.error is not None
    assert "unparseable" in r.error.lower()
    assert r.canonical_smiles is None


def test_custom_config_can_relax_pains_to_admit_quinone():
    # 1,4-naphthoquinone is PAINS-flagged; turning PAINS off should let it through.
    cfg = DrugLikenessConfig(enforce_pains=False, min_qed=0.0)
    from conftest import PAINS_QUINONE

    r = prepare_ligand(PAINS_QUINONE, config=cfg)
    assert r.filter_result is not None
    assert r.filter_result.passed, r.filter_result.reasons
    assert r.pdbqt is not None
