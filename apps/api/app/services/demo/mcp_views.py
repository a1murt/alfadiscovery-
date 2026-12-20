"""Flatten the full demo responses into the compact views the MCP tools return.

WHY A SEPARATE MODULE
---------------------
An agent calling ``check_admet_pains`` does not want 52 endpoint rows, five
catalogue objects and a physicochemical profile; it wants the verdict, the
alerts that caused it, and the few numbers it will quote. But the *decision* must
be the same decision the UI shows, or the demo has two different answers to the
same question depending on who asked.

So these are pure view functions: they take the full response an endpoint would
have returned and drop fields. They compute nothing. Every verdict, probability
and badge here was decided upstream by the same service the HTTP API calls. A
discrepancy between the agent and Tab 2 would therefore have to be a bug in a
view function, which the tests pin down - not a divergence in the science.

The ``note`` field on every view is deliberate. An agent reads prose; it is the
only place where "this structure is a hypothesis" or "no provider is configured"
can survive the flattening. Dropping the honesty metadata would turn a careful
answer into a confident one.
"""

from __future__ import annotations

from ...schemas.demo import (
    AdmetResponse,
    CoFoldingResponse,
    McpAdmetCheck,
    McpBoltzResult,
    McpPeakSummary,
    McpPlantAnalysis,
    McpQbDExperiment,
    McpQbDPlan,
    MetabolomicsResponse,
    PeakVerdict,
    QbDResponse,
    SpectralPeak,
)
from . import admet

# ADMET endpoint names an agent is most likely to be asked about. Taken from the
# service rather than spelled again here: the same four strings also have to
# match ADMET_COLUMN_MAP in scripts/precompute_demo.py, and a rename that reached
# only one of three files would silently turn a computed number into a None.
# Looked up by short key, so reordering the map cannot swap two endpoints.
_BY_KEY = {key: name for name, key in admet.HEADLINE_ENDPOINTS.items()}
_HERG = _BY_KEY["herg"]
_DILI = _BY_KEY["dili"]
_AMES = _BY_KEY["ames"]
_SOLUBILITY = _BY_KEY["solubility_logs"]

_NOVEL_VERDICTS = frozenset(
    {PeakVerdict.NOVEL_DRUGLIKE, PeakVerdict.NOVEL_NON_DRUGLIKE, PeakVerdict.AMBIGUOUS}
)


def _peak_view(peak: SpectralPeak) -> McpPeakSummary:
    return McpPeakSummary(
        peak_id=peak.peak_id,
        mz=peak.mz,
        retention_time_min=peak.retention_time_min,
        verdict=peak.verdict,
        compound_class=peak.compound_class,
        known_as=peak.dereplication.name if peak.dereplication else None,
        candidate_smiles=peak.candidate_smiles,
        qed=peak.drug_likeness_qed,
    )


def plant_view(response: MetabolomicsResponse) -> McpPlantAnalysis:
    """Split the peak table into what is new and what was already known.

    'Ambiguous' peaks are grouped with the novel ones rather than the known ones.
    An ambiguous peak is one the dereplication could not settle - calling it
    known would be the overclaim, and the whole point of the filter is to stop
    the team spending three months isolating a compound that is in the books.
    """
    novel = [_peak_view(p) for p in response.peaks if p.verdict in _NOVEL_VERDICTS]
    known = [_peak_view(p) for p in response.peaks if p.verdict not in _NOVEL_VERDICTS]

    notes = list(response.meta.notes)
    if any(p.structure_is_proposed for p in response.peaks):
        notes.append(
            "Peaks marked with a candidate SMILES carry a PROPOSED structure inferred "
            "from the mass shift against a known reference, not an isolated and "
            "characterised compound."
        )

    return McpPlantAnalysis(
        plant_id=response.plant_id,
        scientific_name=response.scientific_name,
        family=response.family,
        storyline=response.storyline,
        rediscovery_rate=response.counts.rediscovery_rate,
        novel_peaks=novel,
        known_peaks=known,
        data_source=response.meta.data_source,
        note=" ".join(notes),
    )


def _endpoint_value(response: AdmetResponse, name: str) -> float | None:
    for endpoint in response.endpoints:
        if endpoint.name == name:
            return endpoint.value
    return None


def admet_view(response: AdmetResponse) -> McpAdmetCheck:
    """Keep the verdict, the alerts behind it, and the four headline endpoints.

    ``pains_alerts`` carries every structural alert, not only the PAINS ones,
    because the mechanism-versus-interference distinction lives in the alert
    names: an agent that sees only ``PAINS_B:catechol_A(92)`` and drops
    ``BRENK:peroxide`` would conclude artemisinin is clean.
    """
    alerts = [f"{alert.catalog}:{alert.alert_name}" for alert in response.structural_alerts]

    notes = list(response.meta.notes)
    notes.append(response.ood.explanation)
    if response.verdict_reasons:
        notes.append("Reasons: " + "; ".join(response.verdict_reasons))
    if response.meta.pending_precompute:
        notes.append(
            "The model endpoints are not computed in this environment, so hERG, DILI, "
            "AMES and solubility are reported as null rather than as zero."
        )

    return McpAdmetCheck(
        smiles=response.canonical_smiles,
        verdict=response.verdict,
        pains_alerts=alerts,
        ood_status=response.ood.status,
        herg=_endpoint_value(response, _HERG),
        dili=_endpoint_value(response, _DILI),
        ames=_endpoint_value(response, _AMES),
        solubility_logs=_endpoint_value(response, _SOLUBILITY),
        data_source=response.meta.data_source,
        note=" ".join(n for n in notes if n),
    )


def boltz_view(response: CoFoldingResponse) -> McpBoltzResult:
    """Report the complex, or say plainly that there is not one.

    ``binding_probability_pct`` and ``predicted_ic50_um`` stay None when the
    prediction did not run. They are never defaulted to 0.0: a zero here reads as
    'no binding measured', which is a scientific claim, where None reads as 'not
    computed', which is the truth.
    """
    notes = list(response.meta.notes)
    if not response.guardrails.passed:
        notes.append("The request was refused by the payload guardrails; nothing was folded.")
    if response.mmcif_path is None and response.guardrails.passed:
        notes.append("No 3D complex is available for this pair.")
    if response.confidence.iptm is not None:
        notes.append(
            f"Interface confidence ipTM {response.confidence.iptm:.3f} "
            "(below ~0.5 the interface should not be read as a real pose)."
        )

    return McpBoltzResult(
        target_id=response.target_id,
        smiles=response.smiles,
        binding_probability_pct=response.binding_probability_pct,
        predicted_ic50_um=response.predicted_ic50_um,
        mmcif_path=response.mmcif_path,
        provider=response.provider,
        data_source=response.meta.data_source,
        note=" ".join(n for n in notes if n),
    )


def qbd_view(response: QbDResponse) -> McpQbDPlan:
    """Rank the proposed runs, carrying the thermal ceiling and the honest refusal."""
    experiments = [
        McpQbDExperiment(
            rank=index,
            method=point.condition.method,
            temperature_c=point.condition.temperature_c,
            time_min=point.condition.time_min,
            ethanol_fraction=point.condition.ethanol_fraction,
            pressure_bar=point.condition.pressure_bar,
            predicted_purity_pct=point.predicted.purity_pct,
            predicted_yield_pct=point.predicted.yield_pct,
            predicted_bioactive_mg_per_g=point.predicted.bioactive_mg_per_g,
            thermal_degradation_risk=point.thermal_degradation_risk,
        )
        for index, point in enumerate(response.next_experiments, start=1)
    ]

    notes = list(response.meta.notes)
    if response.design_space.constraint_note:
        notes.append(response.design_space.constraint_note)
    if not experiments:
        notes.append("The optimiser proposed no runs for these constraints.")

    return McpQbDPlan(
        plant_family=response.plant_family,
        min_purity_pct=response.design_space.purity_specification_pct,
        thermal_ceiling_c=response.design_space.thermal_ceiling_c,
        experiments=experiments,
        data_source=response.meta.data_source,
        note=" ".join(n for n in notes if n),
    )
