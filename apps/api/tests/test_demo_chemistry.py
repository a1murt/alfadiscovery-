"""Exact-chemistry tests: formulas, adduct m/z, alerts, descriptors.

These assert against published values, not against our own output. If RDKit
changes or a SMILES is edited, these fail - which is the point.
"""

from __future__ import annotations

import pytest
from app.services.demo import chemistry
from app.services.demo.chemistry import ChemistryError

APIGENIN = "Oc1ccc(-c2cc(=O)c3c(O)cc(O)cc3o2)cc1"
ROSMARINIC_ACID = "O=C(O)C(Cc1ccc(O)c(O)c1)OC(=O)/C=C/c1ccc(O)c(O)c1"
ARTEMISININ = "CC1CCC2C(C)C(=O)OC3OC4(C)CCC1C32OO4"
THYMOL = "Cc1ccc(C(C)C)c(O)c1"
GOLDEN_HIT = "C=C1C(=O)OC2C(O)CC3(C)CCC(=O)C(C)C3C12"


class TestFormulaParsing:
    def test_parses_flat_formula(self) -> None:
        assert chemistry.parse_formula("C15H20O4") == {"C": 15, "H": 20, "O": 4}

    def test_single_atom_without_digit(self) -> None:
        assert chemistry.parse_formula("CHN") == {"C": 1, "H": 1, "N": 1}

    @pytest.mark.parametrize("formula", ["", "c15h20o4", "C15H20O4.H2O", "C15(H20)O4", "15CHO"])
    def test_rejects_anything_not_flat(self, formula: str) -> None:
        # A hydrate suffix silently accepted would put an 18 Da error on a
        # 5 ppm axis, so strictness here is load-bearing.
        with pytest.raises(ChemistryError):
            chemistry.parse_formula(formula)

    def test_rejects_unknown_element(self) -> None:
        with pytest.raises(ChemistryError):
            chemistry.monoisotopic_mass("C5Xx2")


class TestExactMass:
    def test_apigenin_monoisotopic_mass(self) -> None:
        # Published monoisotopic mass of C15H10O5.
        assert chemistry.monoisotopic_mass("C15H10O5") == pytest.approx(270.0528, abs=5e-4)

    def test_hydroxylation_shift(self) -> None:
        # +O = 15.9949 Da. This exact shift is the novelty argument for ART-P07.
        shift = chemistry.monoisotopic_mass("C15H20O4") - chemistry.monoisotopic_mass("C15H20O3")
        assert shift == pytest.approx(15.9949, abs=1e-3)


class TestAdducts:
    def test_protonated_adduct(self) -> None:
        mass = chemistry.monoisotopic_mass("C15H10O5")
        assert chemistry.mz_for_adduct(mass, "[M+H]+") == pytest.approx(271.0601, abs=5e-4)

    def test_deprotonated_adduct(self) -> None:
        mass = chemistry.monoisotopic_mass("C15H10O5")
        assert chemistry.mz_for_adduct(mass, "[M-H]-") == pytest.approx(269.0455, abs=5e-4)

    def test_electron_mass_is_not_ignored(self) -> None:
        """[M+H]+ is M + proton, not M + hydrogen atom.

        The difference is one electron (0.549 mDa). On a 270 Da molecule at
        5 ppm (1.35 mDa) that is 40% of the tolerance window - enough to turn a
        correct dereplication into a miss.
        """
        mass = chemistry.monoisotopic_mass("C15H10O5")
        naive = mass + chemistry.monoisotopic_mass("H")
        correct = chemistry.mz_for_adduct(mass, "[M+H]+")
        assert naive - correct == pytest.approx(chemistry.ELECTRON_MASS, abs=1e-9)

    def test_rejects_unknown_adduct(self) -> None:
        with pytest.raises(ChemistryError):
            chemistry.mz_for_adduct(270.0, "[M+2H]2+")


class TestStructuralAlerts:
    def test_catechol_is_flagged_as_pains(self) -> None:
        """The Thymus storyline depends on this exact match.

        Rosmarinic acid carries two catechols and must hit PAINS - it is the
        'active extract, no mechanism' trap Tab 2 exists to catch. Note the
        catalogue: catechol_A lives in PAINS_B, not PAINS_A.
        """
        alerts = chemistry.structural_alerts(ROSMARINIC_ACID)
        catalogs = {a.catalog for a in alerts}
        names = {a.alert_name for a in alerts}
        assert any(c.startswith("PAINS") for c in catalogs)
        assert any("catechol" in n for n in names)

    def test_artemisinin_flags_peroxide(self) -> None:
        """An approved drug carries a reactivity flag.

        This is why Tab 2 separates interference from mechanism: a filter that
        rejects on any alert rejects artemisinin.
        """
        names = {a.alert_name for a in chemistry.structural_alerts(ARTEMISININ)}
        assert "peroxide" in names

    def test_thymol_is_clean(self) -> None:
        assert chemistry.structural_alerts(THYMOL) == []

    def test_golden_hit_is_a_michael_acceptor(self) -> None:
        # The alpha-methylene-gamma-lactone pharmacophore. Expected, and the
        # reason the golden hit is CAUTION rather than PASS.
        names = {a.alert_name for a in chemistry.structural_alerts(GOLDEN_HIT)}
        assert "Michael_acceptor_1" in names


class TestDescriptors:
    def test_golden_hit_is_drug_like(self) -> None:
        physchem = chemistry.describe(GOLDEN_HIT)
        assert physchem.molecular_formula == "C15H20O4"
        assert physchem.lipinski_violations == 0
        assert physchem.qed > 0.5
        assert physchem.heavy_atoms == 19

    def test_canonicalisation_is_stable(self) -> None:
        once = chemistry.canonical_smiles(APIGENIN)
        twice = chemistry.canonical_smiles(once)
        assert once == twice

    def test_invalid_smiles_raises(self) -> None:
        with pytest.raises(ChemistryError):
            chemistry.describe("not-a-molecule")


class TestSimilarity:
    def test_identical_structure_is_one(self) -> None:
        similarity, nearest = chemistry.max_tanimoto(APIGENIN, (APIGENIN,))
        assert similarity == pytest.approx(1.0)
        assert nearest == APIGENIN

    def test_empty_reference_set_returns_zero(self) -> None:
        """No applicability domain is not the same as 'dissimilar'.

        The ADMET service must read 0.0 here as 'no domain established'.
        """
        assert chemistry.max_tanimoto(APIGENIN, ()) == (0.0, None)
