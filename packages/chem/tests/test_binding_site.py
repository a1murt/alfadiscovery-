from __future__ import annotations

import pytest
from chem import extract_binding_site_from_cocrystal


def test_centroid_matches_expected_for_known_ligand(tiny_protein_pdb):
    site = extract_binding_site_from_cocrystal(tiny_protein_pdb, "LIG")
    # Four atoms at the four corners of a unit square at z=30.
    # Centroid is at the geometric center.
    assert site.ligand_id == "LIG"
    assert site.chain_id == "A"
    assert site.n_atoms == 4
    cx, cy, cz = site.centroid
    assert cx == pytest.approx(30.5, abs=1e-3)
    assert cy == pytest.approx(30.5, abs=1e-3)
    assert cz == pytest.approx(30.0, abs=1e-3)


def test_box_includes_padding(tiny_protein_pdb):
    site = extract_binding_site_from_cocrystal(tiny_protein_pdb, "LIG", padding=5.0)
    bx, by, bz = site.box_size
    # Raw extent is 1×1×0; with 5Å padding on each side the box is 11×11×10.
    assert bx == pytest.approx(11.0, abs=1e-3)
    assert by == pytest.approx(11.0, abs=1e-3)
    assert bz == pytest.approx(10.0, abs=1e-3)


def test_padding_parameter_propagates(tiny_protein_pdb):
    site = extract_binding_site_from_cocrystal(tiny_protein_pdb, "LIG", padding=2.5)
    assert site.padding == 2.5
    assert site.box_size[0] == pytest.approx(6.0, abs=1e-3)


def test_missing_ligand_raises(tiny_protein_pdb):
    with pytest.raises(ValueError, match="not found"):
        extract_binding_site_from_cocrystal(tiny_protein_pdb, "ZZZ")
