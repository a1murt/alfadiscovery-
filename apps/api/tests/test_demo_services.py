"""Behaviour of the four tabs' services.

The ADMET tests encode the distinction the gate is built around: assay
interference blocks, a reactive pharmacophore warns. The QbD tests encode that a
specification is a constraint, not a preference.
"""

from __future__ import annotations

import pytest
from app.schemas.demo import (
    AdmetVerdict,
    BotanicalFamily,
    DataSource,
    OodStatus,
    PeakVerdict,
)
from app.services.demo import admet, metabolomics, qbd
from app.services.demo.fixtures import DEFAULT_DATA_DIR, load_bundle, load_qbd_matrix


@pytest.fixture(scope="module")
def bundle():
    return load_bundle()


class TestMetabolomics:
    def test_counts_describe_the_whole_table_even_when_filtered(self, bundle) -> None:
        """A rediscovery rate that moves with a UI slider is unquotable."""
        everything = metabolomics.analyze(
            request_id="t", bundle=bundle, plant_id="PLT-ARTEMISIA"
        )
        filtered = metabolomics.analyze(
            request_id="t", bundle=bundle, plant_id="PLT-ARTEMISIA", min_intensity=50.0
        )
        assert filtered.counts == everything.counts
        assert len(filtered.peaks) < len(everything.peaks)

    def test_peaks_are_returned_most_intense_first(self, bundle) -> None:
        response = metabolomics.analyze(request_id="t", bundle=bundle, plant_id="PLT-THYMUS")
        intensities = [p.intensity for p in response.peaks]
        assert intensities == sorted(intensities, reverse=True)

    def test_verdict_filter(self, bundle) -> None:
        response = metabolomics.analyze(
            request_id="t",
            bundle=bundle,
            plant_id="PLT-ARTEMISIA",
            verdicts=[PeakVerdict.NOVEL_DRUGLIKE],
        )
        assert [p.peak_id for p in response.peaks] == ["ART-P07"]

    def test_curation_note_is_always_surfaced(self, bundle) -> None:
        """The synthetic-chromatogram disclosure must reach the client."""
        response = metabolomics.analyze(request_id="t", bundle=bundle, plant_id="PLT-FERULA")
        assert any("SYNTHETIC" in note for note in response.meta.notes)

    def test_unknown_plant_raises(self, bundle) -> None:
        with pytest.raises(KeyError):
            metabolomics.analyze(request_id="t", bundle=bundle, plant_id="PLT-NOPE")


class TestAdmetGate:
    def _run(self, bundle, molecule_id: str):
        return admet.evaluate(
            request_id="t", bundle=bundle, molecule_id=molecule_id, data_dir=DEFAULT_DATA_DIR
        )

    def test_assay_interference_fails(self, bundle) -> None:
        result = self._run(bundle, "MOL-ROSMARINIC-ACID")
        assert result.verdict is AdmetVerdict.FAIL
        assert any("Assay interference" in reason for reason in result.verdict_reasons)

    def test_reactive_pharmacophore_only_cautions(self, bundle) -> None:
        """Artemisinin is approved. A gate that rejects it is miscalibrated."""
        result = self._run(bundle, "MOL-ARTEMISININ")
        assert result.verdict is AdmetVerdict.CAUTION
        assert any("artemisinin" in reason.lower() for reason in result.verdict_reasons)

    def test_clean_molecule_passes(self, bundle) -> None:
        result = self._run(bundle, "MOL-THYMOL")
        assert result.verdict is AdmetVerdict.PASS
        assert result.structural_alerts == []

    def test_coumarin_lead_cites_the_warfarin_pharmacophore(self, bundle) -> None:
        result = self._run(bundle, "MOL-FERULENOL")
        assert result.verdict is AdmetVerdict.CAUTION
        assert any("warfarin" in reason.lower() for reason in result.verdict_reasons)

    def test_missing_predictions_are_declared_not_zeroed(self, bundle, tmp_path) -> None:
        """An uncomputed endpoint is None and the response says so.

        Pointed at a data directory the precompute pass has never touched, which
        is the state a fresh deployment is in.
        """
        result = admet.evaluate(
            request_id="t", bundle=bundle, molecule_id="MOL-THYMOL", data_dir=tmp_path
        )
        assert result.endpoint_count == 0
        assert all(value is None for value in result.headline_endpoints.values())
        assert result.meta.pending_precompute is True
        assert any("NOT been computed" in reason for reason in result.verdict_reasons)

    def test_precomputed_endpoints_reach_the_client(self, bundle) -> None:
        """Once the pass has run, the model's endpoints are served and labelled."""
        result = self._run(bundle, "MOL-THYMOL")
        assert result.endpoint_count > 0
        assert result.meta.pending_precompute is False
        assert all(endpoint.value is not None for endpoint in result.endpoints)
        assert result.headline_endpoints["herg"] is not None
        assert not any("NOT been computed" in reason for reason in result.verdict_reasons)

    def test_a_proposed_peak_structure_gets_its_endpoints_too(self, bundle) -> None:
        """ART-P07 reaches Tab 2 as a SMILES with no curated id - the cache is keyed
        on its peak_id, and the storyline compound must not come back empty."""
        result = admet.evaluate(
            request_id="t",
            bundle=bundle,
            smiles=next(
                peak.candidate_smiles
                for peak in bundle.plants["PLT-ARTEMISIA"].peaks
                if peak.peak_id == "ART-P07"
            ),
            data_dir=DEFAULT_DATA_DIR,
        )
        assert result.endpoint_count > 0
        assert result.meta.pending_precompute is False

    def test_model_endpoints_do_not_move_the_verdict(self, bundle, tmp_path) -> None:
        """The gate rests on exact evidence; predictions are shown, not voted with."""
        for molecule_id in ("MOL-THYMOL", "MOL-ARTEMISININ", "MOL-ROSMARINIC-ACID"):
            without = admet.evaluate(
                request_id="t", bundle=bundle, molecule_id=molecule_id, data_dir=tmp_path
            )
            assert self._run(bundle, molecule_id).verdict is without.verdict

    def test_ood_proxy_is_labelled_as_a_proxy(self, bundle) -> None:
        """'Similar to our 14 demo compounds' is not 'inside the model's domain'."""
        result = self._run(bundle, "MOL-FERULENOL")
        assert "PROXY" in result.ood.training_set
        assert result.ood.status is OodStatus.OUT_OF_DISTRIBUTION

    def test_boltz_eligibility_tracks_the_heavy_atom_limit(self, bundle) -> None:
        result = self._run(bundle, "MOL-APIGENIN")
        assert result.boltz_eligible is True
        assert result.physchem.heavy_atoms <= 128

    def test_golden_hit_is_caution_with_zero_lipinski_violations(self, bundle) -> None:
        golden = next(
            p for p in bundle.plants["PLT-ARTEMISIA"].peaks if p.peak_id == "ART-P07"
        )
        result = admet.evaluate(
            request_id="t",
            bundle=bundle,
            smiles=golden.candidate_smiles,
            data_dir=DEFAULT_DATA_DIR,
        )
        # Not PASS: the Michael acceptor is real. Not FAIL: it is the mechanism.
        assert result.verdict is AdmetVerdict.CAUTION
        assert result.physchem.lipinski_violations == 0
        assert result.source_plant_id == "PLT-ARTEMISIA"

    def test_requires_an_input(self, bundle) -> None:
        with pytest.raises(ValueError):
            admet.evaluate(request_id="t", bundle=bundle, data_dir=DEFAULT_DATA_DIR)


class TestQbDOptimizer:
    def _optimize(self, family: BotanicalFamily, **overrides):
        params = {
            "request_id": "t",
            "rows": load_qbd_matrix(family),
            "family": family,
            "weight_purity": 1.0,
            "weight_yield": 0.3,
            "weight_bioactivity": 0.8,
            "temperature_ceiling_c": 70.0,
            "min_purity_pct": 80.0,
            "n_suggestions": 5,
        }
        params.update(overrides)
        return qbd.optimize(**params)

    def test_returns_the_requested_number_of_proposals(self) -> None:
        result = self._optimize(BotanicalFamily.EUPHORBIACEAE)
        assert len(result.next_experiments) == 5
        assert result.observed_runs == 60

    def test_is_deterministic(self) -> None:
        """Same inputs, same advice - a demo cannot change its mind on stage."""
        first = self._optimize(BotanicalFamily.EUPHORBIACEAE)
        second = self._optimize(BotanicalFamily.EUPHORBIACEAE)
        assert [p.condition.model_dump() for p in first.next_experiments] == [
            p.condition.model_dump() for p in second.next_experiments
        ]

    def test_no_proposal_exceeds_the_thermal_ceiling(self) -> None:
        for family in BotanicalFamily:
            result = self._optimize(family, temperature_ceiling_c=60.0)
            for point in result.next_experiments:
                assert point.condition.temperature_c <= 60.0
                assert point.thermal_degradation_risk is False

    def test_a_low_ceiling_rules_out_whole_techniques(self) -> None:
        """At 40 C, Soxhlet (70-110 C) cannot appear at all."""
        result = self._optimize(BotanicalFamily.ASTERACEAE, temperature_ceiling_c=40.0)
        methods = {p.condition.method.value for p in result.next_experiments}
        assert "soxhlet" not in methods

    def test_unreachable_criterion_is_reported_not_silently_traded(self) -> None:
        """The behaviour the validation script exists to protect.

        Asked for 98% purity, the optimiser must say it cannot be reached -
        not quietly return a high-yield answer to a purity question.
        """
        result = self._optimize(BotanicalFamily.EUPHORBIACEAE, min_purity_pct=98.0)
        assert any("NO condition reaches" in note for note in result.meta.notes)

    def test_proposals_carry_uncertainty(self) -> None:
        result = self._optimize(BotanicalFamily.EUPHORBIACEAE)
        for point in result.next_experiments:
            assert point.uncertainty is not None
            assert point.uncertainty.purity_sigma > 0
            assert point.is_observed is False

    def test_observed_runs_keep_their_measurements(self) -> None:
        result = self._optimize(BotanicalFamily.LAMIACEAE)
        observed = [p for p in result.points if p.is_observed]
        assert len(observed) == 60
        for point in observed:
            assert point.measured is not None
            assert point.measured == point.predicted

    def test_shap_drivers_cover_every_response(self) -> None:
        result = self._optimize(BotanicalFamily.APIACEAE)
        responses = {d.response for d in result.shap_drivers}
        assert responses == {"bioactive", "yield", "purity"}

    def test_experiment_reduction_is_not_claimed(self) -> None:
        """The '50-70% fewer runs' figure needs a closed-loop study we have not run."""
        result = self._optimize(BotanicalFamily.EUPHORBIACEAE)
        assert result.experiment_reduction_pct is None

    def test_provenance_is_reported(self) -> None:
        result = self._optimize(BotanicalFamily.EUPHORBIACEAE)
        assert result.meta.data_source is DataSource.CURATED_DEMO
        assert "synthetic_rsm_v1" in result.dataset

    def test_runs_fast_enough_for_the_stage(self) -> None:
        """Spec target for Tab 4 is under 4 seconds."""
        result = self._optimize(BotanicalFamily.ASTERACEAE)
        assert result.meta.runtime_ms < 4000
