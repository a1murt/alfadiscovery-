"""Pydantic contracts for the ALFA DISCOVERY v1 interactive demo (`/v1/demo/*`).

These are the Hour-2 "locked contracts" of the 48-hour sprint: the frontend pod,
the metabolomics/QbD pod and the ADMET/Boltz-2 pod all build against *this*
file, so changing a field here is a cross-pod event, not a local edit.

Scope reminder (v1 = Interactive Expert Demo Platform):
  * Zero user uploads. Every request names a *preloaded* dossier, molecule or
    target by id; there is no ``multipart/form-data`` anywhere in this module.
  * Every response is explicit about where its numbers came from
    (:class:`DataSource`). A demo that cannot tell a cached .mmcif from a live
    NVIDIA NIM call is a demo an expert is right to distrust.

Four tabs, four response models:
  Tab 1 Plant X-Ray        -> :class:`MetabolomicsResponse`
  Tab 2 Safety & ADMET     -> :class:`AdmetResponse`
  Tab 3 3D Co-Folding      -> :class:`CoFoldingResponse`
  Tab 4 Task 5 QbD         -> :class:`QbDResponse`
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Shared provenance / envelope
# ---------------------------------------------------------------------------


class DataSource(str, Enum):
    """Where the numbers in a response actually came from.

    ``curated_demo`` is the honest label for v1's preloaded dossiers: values
    that were precomputed offline (see ``scripts/precompute_demo.py``) or, for
    fields the precompute has not filled yet, derived deterministically on CPU
    (RDKit physchem, PAINS SMARTS, exact-mass adducts). It is NOT a claim of
    live GPU inference.

    ``unavailable`` is for a response that carries no result at all - no cache
    entry, no live inference, nothing computed. It exists because labelling an
    empty answer ``curated_demo`` would claim a provenance it does not have, and
    an agent reading only the provenance field would never learn there was no
    answer. An empty state has to be legible as empty.
    """

    CURATED_DEMO = "curated_demo"
    CACHE = "cache"
    LIVE_INFERENCE = "live_inference"
    UNAVAILABLE = "unavailable"


class ComputeBackend(str, Enum):
    """Which engine produced a result — surfaced in the UI status line."""

    RDKIT_CPU = "rdkit_cpu"  # deterministic, in-process, no GPU
    RSM_NUMPY = "rsm_numpy"  # ridge quadratic response surface (CPU fallback for QbD)
    SVC_METABOLOMICS = "svc_metabolomics"  # MassCube + DreaMS + FIORA (GPU 0)
    SVC_ADMET = "svc_admet"  # ADMET-AI / Chemprop v2 (GPU 0)
    SVC_QBD = "svc_qbd"  # TabPFN v2 + BoTorch (GPU 0)
    NIM_CLOUD = "nim_cloud"  # health.api.nvidia.com Boltz-2
    LOCAL_BOLTZ2 = "local_boltz2"  # self-hosted MIT boltz (Version 2)
    FIXTURE = "fixture"  # read straight off disk


class DemoMeta(BaseModel):
    """Attached to every demo response. The UI renders this as a status chip."""

    model_config = ConfigDict(frozen=True)

    data_source: DataSource
    backend: ComputeBackend
    runtime_ms: int = Field(ge=0, description="Wall clock for this request only.")
    cache_key: str | None = Field(
        default=None,
        description="Deterministic key: sha256(plant_id|compound_id|target_id|version).",
    )
    pending_precompute: bool = Field(
        default=False,
        description=(
            "True when a field set in this response is still waiting for the GPU "
            "precompute pass. The UI must show a 'not yet computed' state rather "
            "than a number."
        ),
    )
    computed_at: datetime | None = None
    notes: list[str] = Field(
        default_factory=list,
        description="Human-readable caveats shown verbatim next to the result.",
    )


class BotanicalFamily(str, Enum):
    """The four priority families of the national program."""

    ASTERACEAE = "Asteraceae"
    LAMIACEAE = "Lamiaceae"
    EUPHORBIACEAE = "Euphorbiaceae"
    APIACEAE = "Apiaceae"


class DemoStoryline(str, Enum):
    """What each dossier is on stage to prove."""

    GOLDEN_HIT = "golden_hit"
    PAINS_TRAP = "pains_trap"
    TOXICITY_GUARD = "toxicity_guard"
    QBD_LINK = "qbd_link"


# ---------------------------------------------------------------------------
# Tab 1 — Plant X-Ray (AI metabolomics)
# ---------------------------------------------------------------------------


class PeakVerdict(str, Enum):
    """Dereplication call for one LC-MS/MS peak.

    The whole point of Tab 1: ``KNOWN_REDISCOVERY`` peaks are the ~80% of
    molecules that bioassay-guided isolation keeps rediscovering, and are
    greyed out *before* anyone touches a column.
    """

    KNOWN_REDISCOVERY = "known_rediscovery"
    NOVEL_DRUGLIKE = "novel_druglike"
    NOVEL_NON_DRUGLIKE = "novel_non_druglike"
    AMBIGUOUS = "ambiguous"


class DereplicationMatch(BaseModel):
    """A hit against the curated LOTUS natural-product reference subset."""

    model_config = ConfigDict(frozen=True)

    reference_id: str = Field(description="LOTUS / Wikidata id of the known compound.")
    name: str
    smiles: str
    molecular_formula: str
    exact_mass: float = Field(gt=0, description="Monoisotopic mass, Da.")
    mass_error_ppm: float = Field(
        description="Signed (observed - theoretical) / theoretical * 1e6."
    )
    spectral_cosine: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Cosine between observed MS/MS and FIORA-predicted reference.",
    )
    reported_in_genus: bool = Field(
        description="Whether LOTUS already reports this compound in this genus."
    )


class SpectralPeak(BaseModel):
    """One decoded peak of a crude-extract LC-MS/MS run."""

    model_config = ConfigDict(frozen=True)

    peak_id: str
    mz: float = Field(gt=0)
    retention_time_min: float = Field(ge=0)
    intensity: float = Field(ge=0, description="Relative, 0-100 scale of base peak.")
    adduct: str = Field(description="e.g. [M+H]+, [M-H]-, [M+Na]+.")
    putative_formula: str | None = None
    verdict: PeakVerdict
    verdict_basis: str | None = Field(
        default=None,
        description=(
            "Why the verdict is what it is: exact_mass_and_genus_match, "
            "mass_shift_from_known_parent, formula_matches_known_class_many_isomers, "
            "formula_outside_drug_like_space, class_level_formula_in_drug_like_range, "
            "retention_time_separates_isomers. An expert is entitled to the reasoning, "
            "not just the label."
        ),
    )
    dereplication: DereplicationMatch | None = Field(
        default=None, description="Present for KNOWN_REDISCOVERY / AMBIGUOUS peaks."
    )
    candidate_smiles: str | None = Field(
        default=None,
        description=(
            "Structure carried into Tab 2. For novel peaks this is a *proposed* "
            "structure, flagged as such by `structure_is_proposed`."
        ),
    )
    structure_is_proposed: bool = Field(
        default=False,
        description="True when the structure is a hypothesis, not a confirmed match.",
    )
    compound_class: str | None = Field(
        default=None, description="e.g. flavonoid, sesquiterpene lactone, coumarin."
    )
    drug_likeness_qed: float | None = Field(default=None, ge=0.0, le=1.0)
    dreams_neighbors: list[str] = Field(
        default_factory=list,
        description="Nearest spectra in DreaMS embedding space (reference ids).",
    )
    novelty_score: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="1.0 = no reference within tolerance; 0.0 = exact known match.",
    )


class PlantSummary(BaseModel):
    """Card-level view of a preloaded dossier (Tab 1 selector)."""

    model_config = ConfigDict(frozen=True)

    plant_id: str
    scientific_name: str
    common_name_ru: str | None = None
    common_name_kk: str | None = None
    family: BotanicalFamily
    storyline: DemoStoryline
    storyline_headline_en: str
    storyline_headline_ru: str
    collection_site: str | None = None
    peak_count: int = Field(ge=0)
    novel_peak_count: int = Field(ge=0)


class PlantDossier(BaseModel):
    """Full dossier: summary + extraction/acquisition provenance."""

    model_config = ConfigDict(frozen=True)

    summary: PlantSummary
    plant_part: str
    extraction_solvent: str
    lcms_method: str = Field(description="Column, gradient, ionisation, run length.")
    instrument: str
    spectra_file: str = Field(description="Repo-relative .mzML/.mgf path.")
    curation_note: str = Field(
        description="Mandatory: states whether spectra are real or synthetic."
    )


class PlantListResponse(BaseModel):
    request_id: str
    plants: list[PlantSummary]
    meta: DemoMeta


class PlantDetailResponse(BaseModel):
    request_id: str
    dossier: PlantDossier
    meta: DemoMeta


class MetabolomicsRequest(BaseModel):
    """Body of POST /v1/demo/metabolomics."""

    model_config = ConfigDict(frozen=True)

    plant_id: str = Field(min_length=1, max_length=64)
    min_intensity: float = Field(default=0.0, ge=0.0, le=100.0)
    verdicts: list[PeakVerdict] | None = Field(
        default=None, description="Filter; None = all verdicts."
    )
    force_live: bool = Field(
        default=False,
        description="Bypass the deterministic cache and re-run svc-metabolomics.",
    )


class MetabolomicsCounts(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int = Field(ge=0)
    known_rediscovery: int = Field(ge=0)
    novel_druglike: int = Field(ge=0)
    novel_non_druglike: int = Field(ge=0)
    ambiguous: int = Field(ge=0)
    rediscovery_rate: float = Field(
        ge=0.0, le=1.0, description="known / total — the '~80% already known' number."
    )


class MetabolomicsResponse(BaseModel):
    """Tab 1 payload: the Digital X-Ray of a crude extract."""

    request_id: str
    plant_id: str
    scientific_name: str
    family: BotanicalFamily
    storyline: DemoStoryline
    peaks: list[SpectralPeak]
    counts: MetabolomicsCounts
    reference_library: str = Field(description="e.g. 'LOTUS subset v1 (n=2,431)'.")
    mass_tolerance_ppm: float = Field(gt=0)
    meta: DemoMeta


# ---------------------------------------------------------------------------
# Tab 2 — Safety & ADMET gate
# ---------------------------------------------------------------------------


class AlertSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class StructuralAlert(BaseModel):
    """A PAINS / Brenk / NIH substructure hit from RDKit's FilterCatalog."""

    model_config = ConfigDict(frozen=True)

    catalog: str = Field(description="PAINS_A | PAINS_B | PAINS_C | BRENK | NIH.")
    alert_name: str
    description: str | None = None
    severity: AlertSeverity
    matched_atom_indices: list[int] = Field(
        default_factory=list, description="For 2D highlight in RDKit.js."
    )


class AdmetCategory(str, Enum):
    PHYSCHEM = "physchem"
    ABSORPTION = "absorption"
    DISTRIBUTION = "distribution"
    METABOLISM = "metabolism"
    EXCRETION = "excretion"
    TOXICITY = "toxicity"


class Interpretation(str, Enum):
    FAVORABLE = "favorable"
    CAUTION = "caution"
    UNFAVORABLE = "unfavorable"
    UNKNOWN = "unknown"


class AdmetEndpoint(BaseModel):
    """One predicted ADMET endpoint (radar-chart spoke)."""

    model_config = ConfigDict(frozen=True)

    name: str
    category: AdmetCategory
    value: float | None = Field(
        default=None, description="None when the endpoint has not been computed yet."
    )
    unit: str | None = None
    is_probability: bool = False
    drugbank_percentile: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="ADMET-AI's percentile against approved drugs.",
    )
    interpretation: Interpretation = Interpretation.UNKNOWN
    threshold_note: str | None = None


class OodStatus(str, Enum):
    IN_DISTRIBUTION = "in_distribution"
    BORDERLINE = "borderline"
    OUT_OF_DISTRIBUTION = "out_of_distribution"


class OodAssessment(BaseModel):
    """Applicability-domain check — the UI's confidence badge.

    Plant natural products sit well outside the synthetic-drug chemical space
    most ADMET models were trained on, so this badge is not decoration: it is
    the difference between a prediction and a guess.
    """

    model_config = ConfigDict(frozen=True)

    status: OodStatus
    max_tanimoto_similarity: float = Field(ge=0.0, le=1.0)
    nearest_training_compound: str | None = None
    training_set: str = Field(description="e.g. 'TDC ADMET group (Chemprop v2)'.")
    explanation: str


class PhysChem(BaseModel):
    """RDKit descriptors — deterministic, CPU, always available."""

    model_config = ConfigDict(frozen=True)

    molecular_weight: float = Field(gt=0)
    heavy_atoms: int = Field(gt=0)
    logp: float
    tpsa: float = Field(ge=0)
    hbd: int = Field(ge=0)
    hba: int = Field(ge=0)
    rotatable_bonds: int = Field(ge=0)
    aromatic_rings: int = Field(ge=0)
    qed: float = Field(ge=0.0, le=1.0)
    molecular_formula: str
    lipinski_violations: int = Field(ge=0, le=4)


class AdmetVerdict(str, Enum):
    PASS = "pass"
    CAUTION = "caution"
    FAIL = "fail"


class AdmetRequest(BaseModel):
    """Body of POST /v1/demo/admet.

    Exactly one of ``molecule_id`` / ``smiles`` must be set: v1 accepts SMILES
    only for the 12 curated molecules and Tab-1 peak structures, never as a
    free-text upload channel.
    """

    model_config = ConfigDict(frozen=True)

    molecule_id: str | None = Field(default=None, max_length=64)
    smiles: str | None = Field(default=None, max_length=512)
    force_live: bool = False


class AdmetResponse(BaseModel):
    """Tab 2 payload: the early safety / PAINS gate."""

    request_id: str
    molecule_id: str | None = None
    smiles: str
    canonical_smiles: str
    name: str | None = None
    source_plant_id: str | None = None
    verdict: AdmetVerdict
    verdict_reasons: list[str] = Field(
        default_factory=list, description="Why the gate decided what it decided."
    )
    physchem: PhysChem
    structural_alerts: list[StructuralAlert] = Field(default_factory=list)
    endpoints: list[AdmetEndpoint] = Field(default_factory=list)
    endpoint_count: int = Field(
        ge=0, description="Reported, never hardcoded — depends on the ADMET-AI build."
    )
    headline_endpoints: dict[str, float | None] = Field(
        default_factory=dict,
        description="hERG / DILI / AMES / solubility — the four an expert asks for.",
    )
    ood: OodAssessment
    boltz_eligible: bool = Field(
        description="Passes the <=128 heavy-atom Boltz-2 payload guardrail."
    )
    meta: DemoMeta


# ---------------------------------------------------------------------------
# Tab 3 — 3D co-folding & affinity
# ---------------------------------------------------------------------------


class TargetSummary(BaseModel):
    """A preloaded oncology target, trimmed to a <=600 aa domain for Boltz-2."""

    model_config = ConfigDict(frozen=True)

    target_id: str
    gene_name: str
    uniprot_accession: str
    protein_name: str
    domain_label: str = Field(description="e.g. 'kinase domain'.")
    residue_span: tuple[int, int] = Field(
        description="1-based inclusive [start, end] of the submitted construct."
    )
    sequence_length: int = Field(gt=0, le=600)
    sequence_available: bool = Field(
        description="False until scripts/seed_demo.py fetches it from UniProt."
    )
    binding_site_residues: list[str] = Field(
        default_factory=list,
        description="Annotated pocket residues, e.g. ['K745', 'T790', 'D855'].",
    )
    binding_site_source: str | None = Field(
        default=None,
        description="Provenance of the pocket annotation; None = not yet resolved.",
    )
    reference_pdb_ids: list[str] = Field(default_factory=list)
    indication: str | None = None


class TargetListResponse(BaseModel):
    request_id: str
    targets: list[TargetSummary]
    meta: DemoMeta


class CoFoldingRequest(BaseModel):
    """Body of POST /v1/demo/boltz."""

    model_config = ConfigDict(frozen=True)

    target_id: str = Field(min_length=1, max_length=64)
    molecule_id: str | None = Field(default=None, max_length=64)
    smiles: str | None = Field(default=None, max_length=512)
    force_live: bool = Field(
        default=False,
        description="Re-run live inference on stage instead of serving the cache.",
    )


class StructuralGuardrails(BaseModel):
    """Payload validation done *before* any Boltz-2 call leaves the building."""

    model_config = ConfigDict(frozen=True)

    heavy_atoms: int = Field(ge=0)
    heavy_atom_limit: int = Field(gt=0)
    target_residues: int = Field(ge=0)
    target_residue_limit: int = Field(gt=0)
    affinity_ligands: int = Field(ge=0, description="Must be exactly 1 per call.")
    passed: bool


class ConfidenceMetrics(BaseModel):
    """Boltz-2 structure confidence — not the same thing as binding confidence."""

    model_config = ConfigDict(frozen=True)

    iptm: float | None = Field(default=None, ge=0.0, le=1.0)
    ptm: float | None = Field(default=None, ge=0.0, le=1.0)
    plddt_mean: float | None = Field(default=None, ge=0.0, le=100.0)
    ligand_iptm: float | None = Field(default=None, ge=0.0, le=1.0)


class CoFoldingResponse(BaseModel):
    """Tab 3 payload: protein-ligand complex + predicted affinity."""

    request_id: str
    target_id: str
    gene_name: str
    molecule_id: str | None = None
    smiles: str
    binding_probability_pct: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Boltz-2 affinity_probability_binary x 100.",
    )
    predicted_pic50: float | None = None
    predicted_ic50_um: float | None = Field(default=None, gt=0)
    mmcif_path: str | None = Field(
        default=None, description="Server path of the mmCIF served to Mol*."
    )
    mmcif_url: str | None = Field(
        default=None, description="URL the frontend fetches the structure from."
    )
    confidence: ConfidenceMetrics = Field(default_factory=ConfidenceMetrics)
    guardrails: StructuralGuardrails
    provider: str = Field(description="nim_cloud | local_boltz2 | cache.")
    sampling: dict[str, int] = Field(
        default_factory=dict,
        description="recycling_steps / diffusion_samples actually used.",
    )
    meta: DemoMeta


# ---------------------------------------------------------------------------
# Tab 4 — Task 5 QbD extraction optimizer
# ---------------------------------------------------------------------------


class ExtractionMethod(str, Enum):
    UAE = "ultrasound_assisted"
    SUPERCRITICAL_CO2 = "supercritical_co2"
    MACERATION = "maceration"
    SOXHLET = "soxhlet"


class ExtractionCondition(BaseModel):
    """The X1-X10 factor vector of one extraction run."""

    model_config = ConfigDict(frozen=True)

    method: ExtractionMethod
    temperature_c: float = Field(ge=20.0, le=120.0)
    pressure_bar: float = Field(ge=1.0, le=400.0)
    time_min: float = Field(gt=0, le=480.0)
    solvent: str
    ethanol_fraction: float = Field(ge=0.0, le=1.0)
    solid_liquid_ratio: float = Field(gt=0, description="g solid per mL solvent.")
    ultrasound_power_w: float = Field(ge=0.0, le=1000.0)
    co_solvent_pct: float = Field(ge=0.0, le=30.0)
    particle_size_mm: float = Field(gt=0, le=5.0)
    ph: float = Field(ge=1.0, le=13.0)


class ExtractionOutcome(BaseModel):
    """The Y1-Y3 responses, predicted or measured."""

    model_config = ConfigDict(frozen=True)

    bioactive_mg_per_g: float = Field(ge=0)
    yield_pct: float = Field(ge=0, le=100)
    purity_pct: float = Field(ge=0, le=100)


class PredictionUncertainty(BaseModel):
    """TabPFN posterior spread — small-data models must show their doubt."""

    model_config = ConfigDict(frozen=True)

    bioactive_sigma: float = Field(ge=0)
    yield_sigma: float = Field(ge=0)
    purity_sigma: float = Field(ge=0)


class QbDPoint(BaseModel):
    """One point of the design space: condition -> predicted outcome."""

    model_config = ConfigDict(frozen=True)

    point_id: str
    condition: ExtractionCondition
    predicted: ExtractionOutcome
    uncertainty: PredictionUncertainty | None = None
    measured: ExtractionOutcome | None = Field(
        default=None, description="Set for the rows of the observed 60-run matrix."
    )
    is_observed: bool = Field(
        description="True = wet-lab row; False = model-proposed condition."
    )
    on_pareto_front: bool = False
    acquisition_value: float | None = Field(
        default=None, description="qNEHVI value that justified proposing this run."
    )
    thermal_degradation_risk: bool = Field(
        description="True when temperature_c exceeds the family's thermal ceiling."
    )


class ShapDriver(BaseModel):
    """Global feature attribution for one response variable."""

    model_config = ConfigDict(frozen=True)

    feature: str
    response: str = Field(description="bioactive | yield | purity.")
    mean_abs_shap: float = Field(ge=0)
    direction: str = Field(description="increases | decreases | non_monotonic.")


class DesignSpaceWindow(BaseModel):
    """The ICH Q8 safe operating window the optimizer converged on."""

    model_config = ConfigDict(frozen=True)

    temperature_c: tuple[float, float]
    time_min: tuple[float, float]
    ethanol_fraction: tuple[float, float]
    pressure_bar: tuple[float, float] | None = None
    thermal_ceiling_c: float = Field(
        description="Above this the target bioactive degrades; hard red zone in UI."
    )
    purity_specification_pct: float = Field(
        ge=0.0,
        le=100.0,
        description=(
            "The HPLC purity the optimizer was held to as a hard specification. Carried "
            "on the response so a saved document answers 'which criterion produced this "
            "window?' without the original request."
        ),
    )
    constraint_note: str


class QbDRequest(BaseModel):
    """Body of POST /v1/demo/qbd.

    The three priority weights are what the expert moves on stage; they are
    normalised server-side so the sliders do not have to sum to 1.
    """

    model_config = ConfigDict(frozen=True)

    plant_family: BotanicalFamily
    weight_purity: float = Field(default=1.0, ge=0.0, le=1.0)
    weight_yield: float = Field(default=1.0, ge=0.0, le=1.0)
    weight_bioactivity: float = Field(default=1.0, ge=0.0, le=1.0)
    temperature_ceiling_c: float | None = Field(
        default=None,
        ge=20.0,
        le=120.0,
        description=(
            "Degradation ceiling of the target bioactive. Omit it and the server reads "
            "the ceiling the Task-5 matrix was measured under (70 C for Euphorbiaceae, "
            "85 C for Apiaceae, and so on) - a fixed default would over-constrain three "
            "families out of four. Set it to explore a different one."
        ),
    )
    min_purity_pct: float = Field(default=80.0, ge=0.0, le=100.0)
    n_suggestions: int = Field(default=5, ge=1, le=10)
    force_live: bool = False


class QbDResponse(BaseModel):
    """Tab 4 payload: Pareto frontier + the next 5 lab runs."""

    request_id: str
    plant_family: BotanicalFamily
    dataset: str = Field(description="Which Task-5 matrix backed this run.")
    observed_runs: int = Field(ge=0)
    points: list[QbDPoint]
    next_experiments: list[QbDPoint]
    shap_drivers: list[ShapDriver] = Field(default_factory=list)
    design_space: DesignSpaceWindow
    experiment_reduction_pct: float | None = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Active-learning saving vs. the full factorial, when known.",
    )
    xlsx_export_path: str | None = Field(
        default=None, description="Relative URL of the generated .xlsx."
    )
    meta: DemoMeta


# ---------------------------------------------------------------------------
# Agentic layer (FastMCP) — thin, flattened views of the four responses
# ---------------------------------------------------------------------------


class McpPeakSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    peak_id: str
    mz: float
    retention_time_min: float
    verdict: PeakVerdict
    compound_class: str | None = None
    known_as: str | None = None
    candidate_smiles: str | None = None
    qed: float | None = None


class McpPlantAnalysis(BaseModel):
    """Return type of ``analyze_plant_demo(plant_id)``."""

    model_config = ConfigDict(frozen=True)

    plant_id: str
    scientific_name: str
    family: BotanicalFamily
    storyline: DemoStoryline
    rediscovery_rate: float
    novel_peaks: list[McpPeakSummary]
    known_peaks: list[McpPeakSummary]
    data_source: DataSource
    note: str


class McpAdmetCheck(BaseModel):
    """Return type of ``check_admet_pains(smiles)``."""

    model_config = ConfigDict(frozen=True)

    smiles: str
    verdict: AdmetVerdict
    pains_alerts: list[str]
    ood_status: OodStatus
    herg: float | None = None
    dili: float | None = None
    ames: float | None = None
    solubility_logs: float | None = None
    data_source: DataSource
    note: str


class McpBoltzResult(BaseModel):
    """Return type of ``run_boltz2_demo(target_id, smiles, force_live)``."""

    model_config = ConfigDict(frozen=True)

    target_id: str
    smiles: str
    binding_probability_pct: float | None = None
    predicted_ic50_um: float | None = None
    mmcif_path: str | None = None
    provider: str
    data_source: DataSource
    note: str


class McpQbDExperiment(BaseModel):
    model_config = ConfigDict(frozen=True)

    rank: int = Field(ge=1)
    method: ExtractionMethod
    temperature_c: float
    time_min: float
    ethanol_fraction: float
    pressure_bar: float
    predicted_purity_pct: float
    predicted_yield_pct: float
    predicted_bioactive_mg_per_g: float
    thermal_degradation_risk: bool


class McpQbDPlan(BaseModel):
    """Return type of ``get_qbd_next_experiments(plant_family, min_purity)``."""

    model_config = ConfigDict(frozen=True)

    plant_family: BotanicalFamily
    min_purity_pct: float
    thermal_ceiling_c: float
    experiments: list[McpQbDExperiment]
    data_source: DataSource
    note: str
