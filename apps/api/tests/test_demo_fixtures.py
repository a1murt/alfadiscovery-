"""Fixture integrity and the demo storylines.

Two kinds of test here:

* **Integrity** - the loader must reject an inconsistent fixture rather than
  serve it. A wrong number on a stage is worse than a crash at boot.
* **Storyline** - each dossier exists to demonstrate one thing. If an edit
  quietly breaks the PAINS trap or the golden hit, these fail and say which.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.schemas.demo import BotanicalFamily, DemoStoryline, PeakVerdict
from app.services.demo.fixtures import FixtureError, load_bundle, load_qbd_matrix


@pytest.fixture(scope="module")
def bundle():
    return load_bundle()


class TestIntegrity:
    def test_every_dossier_and_target_loads(self, bundle) -> None:
        assert len(bundle.plants) == 4
        assert len(bundle.targets) == 5
        assert {p.family for p in bundle.plants.values()} == set(BotanicalFamily)

    def test_every_storyline_is_represented_once(self, bundle) -> None:
        storylines = [p.storyline for p in bundle.plants.values()]
        assert sorted(storylines, key=lambda s: s.value) == sorted(
            DemoStoryline, key=lambda s: s.value
        )

    def test_every_target_fits_the_boltz_guardrail(self, bundle) -> None:
        for target in bundle.targets.values():
            assert target.sequence_length <= 600, target.target_id

    def test_mz_is_derived_not_stored(self, bundle) -> None:
        """Spot-check a known peak against the published m/z for apigenin [M+H]+."""
        peak = next(p for p in bundle.plants["PLT-ARTEMISIA"].peaks if p.peak_id == "ART-P01")
        assert peak.mz == pytest.approx(271.0601, abs=1e-3)

    def test_formula_mismatch_is_fatal(self, tmp_path: Path) -> None:
        """The guardrail that makes the whole fixture design trustworthy.

        Declare a formula that the SMILES does not encode and loading must fail
        - not warn, not fall back, not serve the SMILES' own formula instead.
        """
        data_dir = tmp_path / "demo"
        data_dir.mkdir()
        (data_dir / "molecules.json").write_text(
            json.dumps(
                {
                    "molecules": [
                        {
                            "molecule_id": "MOL-WRONG",
                            "name": "Mislabelled apigenin",
                            "smiles": "Oc1ccc(-c2cc(=O)c3c(O)cc(O)cc3o2)cc1",
                            "expected_formula": "C15H10O6",  # apigenin is O5
                            "compound_class": "flavone",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        with pytest.raises(FixtureError, match="C15H10O5"):
            load_bundle(data_dir)

    def test_missing_fixture_directory_is_fatal(self, tmp_path: Path) -> None:
        with pytest.raises(FixtureError, match="missing demo fixture"):
            load_bundle(tmp_path / "nope")


class TestProposedStructures:
    def test_proposed_peaks_are_marked_as_hypotheses(self, bundle) -> None:
        """A novel peak's structure is a hypothesis and must say so.

        This flag is what stops the UI presenting an invented structure as an
        identified compound.
        """
        proposed = [
            peak
            for plant in bundle.plants.values()
            for peak in plant.peaks
            if peak.structure_is_proposed
        ]
        assert proposed, "the demo needs at least one proposed structure"
        for peak in proposed:
            assert peak.verdict in (
                PeakVerdict.NOVEL_DRUGLIKE,
                PeakVerdict.NOVEL_NON_DRUGLIKE,
            )
            assert peak.candidate_smiles
            assert peak.dereplication is not None, (
                f"{peak.peak_id}: a proposed structure must cite the known parent whose "
                "mass shift justifies it"
            )

    def test_unelucidated_peaks_carry_no_structure_and_no_qed(self, bundle) -> None:
        """A peak with only a formula must not acquire a drug-likeness score."""
        euphorbia = bundle.plants["PLT-EUPHORBIA"]
        marker = next(p for p in euphorbia.peaks if p.peak_id == "EUP-P01")
        assert marker.candidate_smiles is None
        assert marker.drug_likeness_qed is None
        assert marker.putative_formula == "C20H28O5"


class TestStorylines:
    def test_artemisia_is_mostly_rediscovery_with_one_golden_hit(self, bundle) -> None:
        artemisia = bundle.plants["PLT-ARTEMISIA"]
        known = [p for p in artemisia.peaks if p.verdict is PeakVerdict.KNOWN_REDISCOVERY]
        golden = [p for p in artemisia.peaks if p.verdict is PeakVerdict.NOVEL_DRUGLIKE]

        # The headline claim of Tab 1: most of what you would have purified is
        # already known.
        assert len(known) / len(artemisia.peaks) >= 0.6
        assert len(golden) == 1
        assert golden[0].peak_id == "ART-P07"
        assert golden[0].drug_likeness_qed and golden[0].drug_likeness_qed > 0.5

    def test_thymus_base_peak_is_the_trap(self, bundle) -> None:
        thymus = bundle.plants["PLT-THYMUS"]
        base_peak = max(thymus.peaks, key=lambda p: p.intensity)
        # The most intense peak - the one an analyst would isolate first - is the
        # polyphenol that Tab 2 rejects.
        assert base_peak.peak_id == "THY-P01"
        assert base_peak.verdict is PeakVerdict.KNOWN_REDISCOVERY

    def test_ferula_lead_cites_a_hepatotoxic_parent(self, bundle) -> None:
        ferula = bundle.plants["PLT-FERULA"]
        lead = next(p for p in ferula.peaks if p.peak_id == "FER-P01")
        assert lead.verdict is PeakVerdict.NOVEL_DRUGLIKE
        assert lead.dereplication is not None
        assert lead.dereplication.name == "Ferulenol"

    def test_euphorbia_has_a_qbd_marker(self, bundle) -> None:
        assert bundle.plants["PLT-EUPHORBIA"].qbd_marker_peak_id == "EUP-P01"


class TestQbDMatrices:
    @pytest.mark.parametrize("family", list(BotanicalFamily))
    def test_every_family_has_sixty_runs(self, family: BotanicalFamily) -> None:
        rows = load_qbd_matrix(family)
        assert len(rows) == 60
        assert {r.data_origin for r in rows} == {"synthetic_rsm_v1"}

    def test_purity_and_yield_genuinely_conflict(self) -> None:
        """Without this correlation the 'Pareto frontier' is decoration.

        Heat and long contact raise total extracted mass and lower the target's
        share of it. If these two ever stop fighting, Tab 4 has no trade-off to
        show and the sliders mean nothing.
        """
        import statistics as stats

        rows = load_qbd_matrix(BotanicalFamily.ASTERACEAE)
        purity = [r.purity_pct for r in rows]
        yields = [r.yield_pct for r in rows]
        mean_p, mean_y = stats.mean(purity), stats.mean(yields)
        pairs = zip(purity, yields, strict=True)
        covariance = sum((p - mean_p) * (y - mean_y) for p, y in pairs) / len(rows)
        correlation = covariance / (stats.pstdev(purity) * stats.pstdev(yields))
        assert correlation < -0.2, f"purity/yield correlation is {correlation:+.2f}"

    def test_hot_runs_destroy_the_marker(self) -> None:
        """The thermal cliff above the ceiling must be visible in the data."""
        rows = load_qbd_matrix(BotanicalFamily.EUPHORBIACEAE)
        cool = [r.bioactive_mg_per_g for r in rows if r.temperature_c <= 70.0]
        hot = [r.bioactive_mg_per_g for r in rows if r.temperature_c >= 100.0]
        assert hot, "the matrix should contain runs above the ceiling"
        assert max(hot) < max(cool)
