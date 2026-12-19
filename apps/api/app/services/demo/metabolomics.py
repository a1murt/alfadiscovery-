"""Tab 1 - the Digital X-Ray: dereplication of a crude-extract peak table.

The scientific claim of this tab is narrow and defensible: *before you purify
anything, find out which peaks are already known.* Roughly four of five
molecules recovered by classical bioassay-guided isolation turn out to be
rediscoveries, and every one of them costs weeks of column chemistry and an NMR
slot to confirm what a database already knew.

What this service does NOT do: it does not elucidate structures from spectra.
Generative spectrum-to-structure models (DiffMS, MADGEN) are explicitly out of
scope for v1. Peaks whose structure is unknown stay unknown here, and they are
reported as unknown - with a formula, a compound class and nothing more.
"""

from __future__ import annotations

import time

from ...schemas.demo import (
    ComputeBackend,
    DataSource,
    DemoMeta,
    MetabolomicsCounts,
    MetabolomicsResponse,
    PeakVerdict,
    PlantDossier,
    PlantSummary,
    SpectralPeak,
)
from .fixtures import DemoBundle, DemoPlant


def _counts(peaks: tuple[SpectralPeak, ...] | list[SpectralPeak]) -> MetabolomicsCounts:
    total = len(peaks)
    known = sum(1 for p in peaks if p.verdict is PeakVerdict.KNOWN_REDISCOVERY)
    novel_drug = sum(1 for p in peaks if p.verdict is PeakVerdict.NOVEL_DRUGLIKE)
    novel_other = sum(1 for p in peaks if p.verdict is PeakVerdict.NOVEL_NON_DRUGLIKE)
    ambiguous = sum(1 for p in peaks if p.verdict is PeakVerdict.AMBIGUOUS)

    return MetabolomicsCounts(
        total=total,
        known_rediscovery=known,
        novel_druglike=novel_drug,
        novel_non_druglike=novel_other,
        ambiguous=ambiguous,
        rediscovery_rate=round(known / total, 3) if total else 0.0,
    )


def plant_summary(plant: DemoPlant) -> PlantSummary:
    novel = sum(
        1
        for p in plant.peaks
        if p.verdict in (PeakVerdict.NOVEL_DRUGLIKE, PeakVerdict.NOVEL_NON_DRUGLIKE)
    )
    return PlantSummary(
        plant_id=plant.plant_id,
        scientific_name=plant.scientific_name,
        common_name_ru=plant.common_name_ru,
        common_name_kk=plant.common_name_kk,
        family=plant.family,
        storyline=plant.storyline,
        storyline_headline_en=plant.storyline_headline_en,
        storyline_headline_ru=plant.storyline_headline_ru,
        collection_site=plant.collection_site,
        peak_count=len(plant.peaks),
        novel_peak_count=novel,
    )


def plant_dossier(plant: DemoPlant) -> PlantDossier:
    return PlantDossier(
        summary=plant_summary(plant),
        plant_part=plant.plant_part,
        extraction_solvent=plant.extraction_solvent,
        lcms_method=plant.lcms_method,
        instrument=plant.instrument,
        spectra_file=plant.spectra_file,
        curation_note=plant.curation_note,
    )


def analyze(
    *,
    request_id: str,
    bundle: DemoBundle,
    plant_id: str,
    min_intensity: float = 0.0,
    verdicts: list[PeakVerdict] | None = None,
) -> MetabolomicsResponse:
    """Decode one preloaded dossier into a filtered, sorted peak table."""
    started = time.perf_counter()

    plant = bundle.plants.get(plant_id)
    if plant is None:
        raise KeyError(plant_id)

    # Counts are computed over the FULL peak table, before filtering: a
    # rediscovery rate that changes when the user drags an intensity slider is
    # a statistic nobody can quote.
    counts = _counts(plant.peaks)

    selected = [p for p in plant.peaks if p.intensity >= min_intensity]
    if verdicts:
        wanted = set(verdicts)
        selected = [p for p in selected if p.verdict in wanted]

    # Most intense first - the order a chromatogram is actually read in.
    selected.sort(key=lambda p: p.intensity, reverse=True)

    runtime_ms = int((time.perf_counter() - started) * 1000)

    notes = [plant.curation_note]
    if plant.qbd_marker_peak_id:
        notes.append(
            f"{plant.qbd_marker_peak_id} is the bioactive marker driving the Tab-4 "
            "extraction matrix for this family."
        )
    if min_intensity > 0 or verdicts:
        notes.append(
            f"Showing {len(selected)} of {counts.total} peaks after filtering; "
            "the counts above describe the whole table."
        )

    return MetabolomicsResponse(
        request_id=request_id,
        plant_id=plant.plant_id,
        scientific_name=plant.scientific_name,
        family=plant.family,
        storyline=plant.storyline,
        peaks=selected,
        counts=counts,
        reference_library=bundle.reference_library,
        mass_tolerance_ppm=bundle.mass_tolerance_ppm,
        meta=DemoMeta(
            data_source=DataSource.CURATED_DEMO,
            backend=ComputeBackend.FIXTURE,
            runtime_ms=runtime_ms,
            notes=notes,
        ),
    )
