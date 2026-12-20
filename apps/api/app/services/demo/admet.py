"""Tab 2 - the early safety / PAINS gate.

The gate answers one question: *should this molecule be allowed to consume
wet-lab budget?* It answers it from three sources, in descending order of
certainty:

1. **Substructure alerts** (RDKit, exact): published SMARTS patterns matched
   against the structure. Not a prediction - a fact about the molecule.
2. **Physicochemistry** (RDKit, exact): MW, logP, HBD/HBA, QED, Lipinski.
3. **ADMET-AI endpoints** (Chemprop v2, predicted): served from the GPU
   precompute when it has run, and reported as *not computed* when it has not.
   Never as zeros.

THE DISTINCTION THAT MAKES THIS GATE WORTH TRUSTING
---------------------------------------------------
A naive filter treats every structural alert as a rejection. Run that filter
over this very platform's demo set and it rejects **artemisinin** - an approved
antimalarial - because RDKit flags its endoperoxide, and it rejects the golden
hit of Tab 1 because an alpha-methylene-gamma-lactone is a Michael acceptor.

Those two flags are not noise and they are not disqualifications: they are the
*mechanism*. Sesquiterpene lactones work by covalent addition to cysteine
thiols; artemisinin works by iron-mediated peroxide cleavage. So this module
separates two kinds of alert:

* **Assay interference** (PAINS catechols, quinones, aggregators) - the
  molecule produces a *false* result. It wastes animal studies on an effect
  that was never real. This blocks.
* **Reactive pharmacophore** (peroxide, Michael acceptor) - the molecule
  produces a real effect by a reactive mechanism, with approved precedent. This
  warns, with the precedent named, and a chemist decides.

Collapsing those two into one "has alert" boolean is how a platform loses an
expert audience in the first five minutes.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from ...schemas.demo import (
    AdmetCategory,
    AdmetEndpoint,
    AdmetResponse,
    AdmetVerdict,
    AlertSeverity,
    ComputeBackend,
    DataSource,
    DemoMeta,
    Interpretation,
    OodAssessment,
    OodStatus,
    StructuralAlert,
)
from . import chemistry
from .fixtures import DemoBundle

# Boltz-2 payload guardrail (see spec section 7: "hard-code payload guardrails").
BOLTZ_HEAVY_ATOM_LIMIT = 128

# Alert name -> (is_mechanism, explanation). `is_mechanism` True means the alert
# describes how the compound class is believed to work rather than a reason to
# distrust an assay readout.
ALERT_CONTEXT: dict[str, tuple[bool, str]] = {
    "peroxide": (
        True,
        "Endoperoxide. Reactive, and the basis of artemisinin's approved antimalarial "
        "mechanism. Flag it, do not reject on it.",
    ),
    "Michael_acceptor_1": (
        True,
        "Michael acceptor. In sesquiterpene lactones the alpha-methylene-gamma-lactone "
        "is the pharmacophore - covalent addition to cysteine thiols (parthenolide, "
        "arglabin). Expect selectivity questions, not a rejection.",
    ),
    "acrylate": (
        True,
        "Same alpha-methylene carbonyl as the lactone warhead; reported here because the "
        "NIH rule set names it separately.",
    ),
    "halo_acrylate": (
        True,
        "NIH rule-set alias of the acrylate pattern - no halogen is present in this "
        "molecule unless its formula says so.",
    ),
    "catechol_A(92)": (
        False,
        "Catechol. Redox-cycles, generates peroxide in assay buffer, chelates metals and "
        "kills cells independently of any target. The classic source of 'active extract, "
        "no mechanism'.",
    ),
    "catechol": (
        False,
        "Catechol substructure - assay interference and rapid conjugative metabolism.",
    ),
    "gte_5_phenolic_OH": (
        False,
        "Five or more phenolic hydroxyls: aggregation, protein precipitation and "
        "promiscuous inhibition. Tannin-like behaviour.",
    ),
    "cumarine": (
        False,
        "Coumarin core. Relevant rather than merely cosmetic here: 4-hydroxycoumarin is "
        "the warfarin pharmacophore, so anticoagulant activity and CYP interactions are "
        "the expected liabilities.",
    ),
    "isolated_alkene": (
        True,
        "Isolated alkene - ubiquitous in terpenoids and essentially uninformative for "
        "this chemical space.",
    ),
}

# Similarity thresholds for the proxy applicability domain.
OOD_IN_DISTRIBUTION = 0.50
OOD_BORDERLINE = 0.30


def _classify_alerts(alerts: list[StructuralAlert]) -> tuple[list[str], list[str], list[str]]:
    """Split alerts into (blocking interference, mechanism warnings, unclassified)."""
    interference: list[str] = []
    mechanism: list[str] = []
    unclassified: list[str] = []

    for alert in alerts:
        known = ALERT_CONTEXT.get(alert.alert_name)
        if known is None:
            unclassified.append(f"{alert.catalog}/{alert.alert_name}")
            continue
        is_mechanism, _ = known
        label = f"{alert.catalog}/{alert.alert_name}"
        if is_mechanism:
            mechanism.append(label)
        elif alert.severity is AlertSeverity.CRITICAL:
            interference.append(label)
        else:
            # A non-critical interference pattern (e.g. BRENK catechol duplicating
            # a PAINS hit) is reported but does not block on its own.
            mechanism.append(label)

    return interference, mechanism, unclassified


def _assess_ood(
    canonical: str,
    bundle: DemoBundle,
    precomputed: dict | None,
) -> OodAssessment:
    """Applicability domain for the ADMET predictions.

    When the GPU precompute has run, it carries ADMET-AI's own similarity to its
    TDC training set and we use that. Until then we fall back to a *proxy*: the
    demo's own reference library, with the molecule itself excluded. The proxy is
    labelled as a proxy, because "similar to our 14 demo compounds" is not the
    same claim as "inside the model's applicability domain", and conflating them
    would be exactly the kind of quiet overclaim this badge exists to prevent.
    """
    if precomputed and "ood" in precomputed:
        raw = precomputed["ood"]
        return OodAssessment(
            status=OodStatus(raw["status"]),
            max_tanimoto_similarity=float(raw["max_tanimoto_similarity"]),
            nearest_training_compound=raw.get("nearest_training_compound"),
            training_set=raw.get("training_set", "TDC ADMET group (Chemprop v2)"),
            explanation=raw.get("explanation", ""),
        )

    references = tuple(s for s in bundle.reference_smiles if s != canonical)
    similarity, nearest = chemistry.max_tanimoto(canonical, references)

    if similarity >= OOD_IN_DISTRIBUTION:
        status = OodStatus.IN_DISTRIBUTION
    elif similarity >= OOD_BORDERLINE:
        status = OodStatus.BORDERLINE
    else:
        status = OodStatus.OUT_OF_DISTRIBUTION

    return OodAssessment(
        status=status,
        max_tanimoto_similarity=similarity,
        nearest_training_compound=nearest,
        training_set=(
            "built-in reference library (PROXY - ADMET-AI training similarity not yet computed)"
        ),
        explanation=(
            f"Nearest neighbour in the built-in reference library is {similarity:.2f} Tanimoto "
            "(Morgan r=2, 2048 bits). This is a stand-in for the real applicability-domain "
            "check against the ADMET-AI training set, which the GPU precompute has not run "
            "yet. Plant natural products generally sit outside synthetic-drug chemical "
            "space, so treat every predicted endpoint here as indicative, not decisive."
        ),
    )


def _load_precomputed(cache_id: str | None, data_dir: Path) -> dict | None:
    """Read precomputed ADMET for one structure, if the pass has run.

    ``cache_id`` is a curated molecule_id, or the peak_id of a proposed
    structure: precompute_demo.py keys both kinds of file the same way, and the
    two storyline peaks (ART-P07, FER-P01) only ever reach Tab 2 as peaks.
    """
    if not cache_id:
        return None
    path = data_dir / "precomputed" / "admet" / f"{cache_id}.json"
    if not path.is_file():
        return None
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


# The four endpoints an expert asks for first, keyed by the name the precompute
# writes (ADMET_COLUMN_MAP in apps/api/scripts/precompute_demo.py). Three files
# are joined by these strings and none imports another, so they are written down
# once here and read from here; test_headline_endpoint_names_match_the_precompute_map
# is what keeps them in step.
HEADLINE_ENDPOINTS: dict[str, str] = {
    "hERG channel blockade": "herg",
    "Drug-induced liver injury": "dili",
    "Ames mutagenicity": "ames",
    "Aqueous solubility": "solubility_logs",
}


def _endpoints_from_precompute(precomputed: dict) -> list[AdmetEndpoint]:
    return [
        AdmetEndpoint(
            name=row["name"],
            category=AdmetCategory(row["category"]),
            value=row.get("value"),
            unit=row.get("unit"),
            is_probability=bool(row.get("is_probability", False)),
            drugbank_percentile=row.get("drugbank_percentile"),
            interpretation=Interpretation(row.get("interpretation", "unknown")),
            threshold_note=row.get("threshold_note"),
        )
        for row in precomputed.get("endpoints", [])
    ]


def evaluate(
    *,
    request_id: str,
    bundle: DemoBundle,
    smiles: str | None = None,
    molecule_id: str | None = None,
    data_dir: Path,
) -> AdmetResponse:
    """Run the Tab-2 gate on one molecule."""
    started = time.perf_counter()

    name: str | None = None
    source_plant_id: str | None = None

    if molecule_id:
        molecule = bundle.molecules.get(molecule_id)
        if molecule is None:
            raise KeyError(molecule_id)
        smiles = molecule.canonical_smiles
        name = molecule.name
    if not smiles:
        raise ValueError("either molecule_id or smiles is required")

    canonical = chemistry.canonical_smiles(smiles)

    # A SMILES that matches a curated molecule is labelled with its name even
    # when it arrived as a raw string (e.g. carried over from a Tab-1 peak).
    if name is None:
        for candidate in bundle.molecules.values():
            if candidate.canonical_smiles == canonical:
                name = candidate.name
                molecule_id = candidate.molecule_id
                break

    # Which dossier does this structure come from? Used by the UI breadcrumb.
    # A proposed structure has no curated molecule_id, so its peak_id is what the
    # precompute filed it under.
    peak_id: str | None = None
    for plant in bundle.plants.values():
        for peak in plant.peaks:
            if peak.candidate_smiles and chemistry.canonical_smiles(
                peak.candidate_smiles
            ) == canonical:
                source_plant_id = plant.plant_id
                peak_id = peak.peak_id
                break
        if source_plant_id:
            break

    physchem = chemistry.describe(canonical)
    alerts = chemistry.structural_alerts(canonical)
    interference, mechanism, unclassified = _classify_alerts(alerts)

    precomputed = _load_precomputed(molecule_id or peak_id, data_dir)
    endpoints = _endpoints_from_precompute(precomputed) if precomputed else []
    ood = _assess_ood(canonical, bundle, precomputed)

    reasons: list[str] = []
    verdict = AdmetVerdict.PASS

    if interference:
        verdict = AdmetVerdict.FAIL
        for label in interference:
            alert_name = label.split("/", 1)[1]
            _, explanation = ALERT_CONTEXT[alert_name]
            reasons.append(f"Assay interference - {label}: {explanation}")

    if mechanism:
        if verdict is AdmetVerdict.PASS:
            verdict = AdmetVerdict.CAUTION
        for label in mechanism:
            alert_name = label.split("/", 1)[1]
            context = ALERT_CONTEXT.get(alert_name)
            if context:
                reasons.append(f"Reactive pharmacophore - {label}: {context[1]}")

    if unclassified:
        if verdict is AdmetVerdict.PASS:
            verdict = AdmetVerdict.CAUTION
        reasons.append(
            "Unclassified structural alerts: " + ", ".join(sorted(unclassified))
            + ". Not triaged by this platform - review manually."
        )

    if physchem.lipinski_violations >= 2:
        if verdict is AdmetVerdict.PASS:
            verdict = AdmetVerdict.CAUTION
        reasons.append(
            f"{physchem.lipinski_violations} Lipinski violations "
            f"(MW {physchem.molecular_weight}, logP {physchem.logp}) - oral exposure unlikely."
        )

    if ood.status is OodStatus.OUT_OF_DISTRIBUTION:
        if verdict is AdmetVerdict.PASS:
            verdict = AdmetVerdict.CAUTION
        reasons.append(
            "Out of distribution: predicted endpoints for this structure carry low "
            "confidence regardless of their values."
        )

    if not endpoints:
        reasons.append(
            "ADMET-AI endpoints (hERG, DILI, AMES, solubility and the rest) have NOT been "
            "computed for this molecule - the verdict above rests on exact substructure and "
            "physicochemical evidence only."
        )

    if verdict is AdmetVerdict.PASS:
        reasons.append(
            "No interference patterns, no reactive pharmacophore, fewer than two Lipinski "
            "violations, and inside the reference domain."
        )

    headline: dict[str, float | None] = dict.fromkeys(HEADLINE_ENDPOINTS.values())
    for endpoint in endpoints:
        key = HEADLINE_ENDPOINTS.get(endpoint.name)
        if key:
            headline[key] = endpoint.value

    runtime_ms = int((time.perf_counter() - started) * 1000)

    return AdmetResponse(
        request_id=request_id,
        molecule_id=molecule_id,
        smiles=smiles,
        canonical_smiles=canonical,
        name=name,
        source_plant_id=source_plant_id,
        verdict=verdict,
        verdict_reasons=reasons,
        physchem=physchem,
        structural_alerts=alerts,
        endpoints=endpoints,
        endpoint_count=len(endpoints),
        headline_endpoints=headline,
        ood=ood,
        boltz_eligible=physchem.heavy_atoms <= BOLTZ_HEAVY_ATOM_LIMIT,
        meta=DemoMeta(
            data_source=DataSource.CURATED_DEMO,
            backend=ComputeBackend.SVC_ADMET if endpoints else ComputeBackend.RDKIT_CPU,
            runtime_ms=runtime_ms,
            pending_precompute=not endpoints,
            notes=[
                "Substructure alerts and physicochemistry are exact RDKit results, not predictions."
            ]
            + (
                []
                if endpoints
                else [
                    "The 52-endpoint ADMET-AI radar is empty because svc-admet has not run the "
                    "precompute pass for this molecule."
                ]
            ),
        ),
    )
