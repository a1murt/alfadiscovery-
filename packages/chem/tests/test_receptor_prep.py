from __future__ import annotations

from chem import prepare_receptor


def test_strips_waters_and_ligands_keeps_metals(tiny_protein_pdb):
    result = prepare_receptor(tiny_protein_pdb, keep_chains=["A"], keep_metals=True)
    assert result.error is None, result.error
    # Two HOH dropped, one LIG dropped (ZN retained).
    assert result.dropped_water_count == 2
    assert result.dropped_hetatm_count == 1
    assert any(c.has_metals for c in result.chains)
    # ZN line should survive into cleaned PDB.
    assert "ZN" in (result.cleaned_pdb or "")
    assert "HOH" not in (result.cleaned_pdb or "")
    assert "LIG" not in (result.cleaned_pdb or "")


def test_drops_metals_when_requested(tiny_protein_pdb):
    result = prepare_receptor(tiny_protein_pdb, keep_chains=["A"], keep_metals=False)
    assert result.dropped_hetatm_count == 2  # LIG + ZN
    assert not any(c.has_metals for c in result.chains)


def test_chain_selection_respected(tiny_protein_pdb):
    a_only = prepare_receptor(tiny_protein_pdb, keep_chains=["A"])
    b_only = prepare_receptor(tiny_protein_pdb, keep_chains=["B"])
    assert a_only.residue_count > b_only.residue_count
    assert {c.chain_id for c in a_only.chains} == {"A"}
    assert {c.chain_id for c in b_only.chains} == {"B"}


def test_default_chain_is_first(tiny_protein_pdb):
    result = prepare_receptor(tiny_protein_pdb)
    assert {c.chain_id for c in result.chains} == {"A"}


def test_unknown_requested_chain_falls_back_to_first(tiny_protein_pdb):
    result = prepare_receptor(tiny_protein_pdb, keep_chains=["Z"])
    assert {c.chain_id for c in result.chains} == {"A"}


def test_pdbqt_emitted_for_standard_residues(tiny_protein_pdb):
    result = prepare_receptor(tiny_protein_pdb, keep_chains=["A"])
    assert result.pdbqt is not None
    # Meeko adds polar Hs from templates, so PDBQT atom count > input atom count.
    pdbqt_atoms = [line for line in result.pdbqt.splitlines() if line.startswith("ATOM")]
    assert len(pdbqt_atoms) > 13  # 13 backbone+CB atoms in chain A protein residues
    assert result.valid_monomers >= 3
    assert result.ignored_monomers == 0


def test_non_default_ph_warns_but_does_not_fail(tiny_protein_pdb):
    result = prepare_receptor(tiny_protein_pdb, keep_chains=["A"], ph=5.0)
    assert result.pdbqt is not None
    assert any("pH" in w for w in result.warnings)
