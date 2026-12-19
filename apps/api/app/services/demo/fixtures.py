"""Load and validate the preloaded demo dossiers.

Design rule: **fixtures store facts, the loader derives numbers.** A peak's m/z,
molecular formula, exact mass, QED and descriptors are never typed into JSON -
they are computed here from the referenced structure. That makes it impossible
for a peak table to disagree with its own chemistry.

Validation is intentionally fatal. If a curated SMILES does not reproduce its
declared formula, the process refuses to start rather than serving a plausible
wrong number to an expert audience. A demo that crashes at boot is a bad
morning; a demo that quietly shows the wrong mass is a bad reputation.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import structlog

from ...schemas.demo import (
    BotanicalFamily,
    DemoStoryline,
    DereplicationMatch,
    PeakVerdict,
    PhysChem,
    SpectralPeak,
    TargetSummary,
)
from . import chemistry

_log = structlog.get_logger(__name__)

# fixtures.py lives at <root>/apps/api/app/services/demo/fixtures.py
REPO_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_DATA_DIR = REPO_ROOT / "data" / "demo"


class FixtureError(RuntimeError):
    """A curated fixture is internally inconsistent. Always fatal at startup."""


# ---------------------------------------------------------------------------
# Resolved fixture types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DemoMolecule:
    molecule_id: str
    name: str
    smiles: str
    canonical_smiles: str
    formula: str
    compound_class: str
    occurs_in_genera: tuple[str, ...]
    role: str
    comment: str
    physchem: PhysChem


@dataclass(frozen=True)
class DemoPlant:
    plant_id: str
    scientific_name: str
    common_name_ru: str | None
    common_name_kk: str | None
    family: BotanicalFamily
    storyline: DemoStoryline
    storyline_headline_en: str
    storyline_headline_ru: str
    collection_site: str | None
    plant_part: str
    extraction_solvent: str
    lcms_method: str
    instrument: str
    spectra_file: str
    curation_note: str
    peaks: tuple[SpectralPeak, ...]
    qbd_marker_peak_id: str | None = None
    peak_notes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class QbDRow:
    """One row of a Task-5 extraction matrix."""

    run_id: str
    method: str
    temperature_c: float
    pressure_bar: float
    time_min: float
    solvent: str
    ethanol_fraction: float
    solid_liquid_ratio: float
    ultrasound_power_w: float
    co_solvent_pct: float
    particle_size_mm: float
    ph: float
    bioactive_mg_per_g: float
    yield_pct: float
    purity_pct: float
    thermal_ceiling_c: float
    data_origin: str


@dataclass(frozen=True)
class DemoBundle:
    """Everything the demo serves, loaded once and shared."""

    molecules: dict[str, DemoMolecule]
    plants: dict[str, DemoPlant]
    targets: dict[str, TargetSummary]
    reference_library: str
    mass_tolerance_ppm: float
    target_notes: dict[str, str]

    @property
    def reference_smiles(self) -> tuple[str, ...]:
        """Applicability-domain reference set for the OOD badge."""
        return tuple(m.canonical_smiles for m in self.molecules.values())


# ---------------------------------------------------------------------------
# Novelty scoring
# ---------------------------------------------------------------------------

# Verdict -> novelty score. Documented here rather than stored per peak, so the
# scale means the same thing in every dossier:
#   0.00  an exact reference match within tolerance
#   0.35  formula matches a known compound class, isomers unresolved
#   0.85  no reference match, but a mass-shift relative of a known compound
#   1.00  no reference anywhere near it
_NOVELTY_BY_VERDICT: dict[PeakVerdict, float] = {
    PeakVerdict.KNOWN_REDISCOVERY: 0.0,
    PeakVerdict.AMBIGUOUS: 0.35,
    PeakVerdict.NOVEL_DRUGLIKE: 1.0,
    PeakVerdict.NOVEL_NON_DRUGLIKE: 1.0,
}


def _novelty_score(verdict: PeakVerdict, has_nearest_reference: bool) -> float:
    base = _NOVELTY_BY_VERDICT[verdict]
    if base == 1.0 and has_nearest_reference:
        return 0.85
    return base


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _read_json(path: Path) -> dict:
    if not path.is_file():
        raise FixtureError(f"missing demo fixture: {path}")
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _load_molecules(path: Path) -> dict[str, DemoMolecule]:
    payload = _read_json(path)
    molecules: dict[str, DemoMolecule] = {}

    for raw in payload["molecules"]:
        smiles = raw["smiles"]
        expected = raw["expected_formula"]
        try:
            actual = chemistry.molecular_formula(smiles)
        except chemistry.ChemistryError as exc:
            raise FixtureError(f"{raw['molecule_id']}: {exc}") from exc

        if actual != expected:
            # The whole point of shipping expected_formula: a mistyped or
            # misremembered SMILES dies here, loudly, at startup.
            raise FixtureError(
                f"{raw['molecule_id']}: SMILES encodes {actual}, fixture declares "
                f"{expected}. One of them is wrong - fix the fixture before serving it."
            )

        molecules[raw["molecule_id"]] = DemoMolecule(
            molecule_id=raw["molecule_id"],
            name=raw["name"],
            smiles=smiles,
            canonical_smiles=chemistry.canonical_smiles(smiles),
            formula=actual,
            compound_class=raw["compound_class"],
            occurs_in_genera=tuple(raw.get("occurs_in_genera", ())),
            role=raw.get("role", "unspecified"),
            comment=raw.get("comment", ""),
            physchem=chemistry.describe(smiles),
        )

    return molecules


def _resolve_peak(
    raw: dict,
    molecules: dict[str, DemoMolecule],
    *,
    plant_id: str,
) -> SpectralPeak:
    """Turn a fixture peak into a fully derived :class:`SpectralPeak`."""
    verdict = PeakVerdict(raw["verdict"])
    molecule_id = raw.get("molecule_id")
    proposed_smiles = raw.get("proposed_smiles")
    declared_formula = raw.get("expected_formula")

    smiles: str | None = None
    formula: str | None = None
    qed: float | None = None

    if molecule_id:
        molecule = molecules.get(molecule_id)
        if molecule is None:
            raise FixtureError(f"{plant_id}/{raw['peak_id']}: unknown molecule_id {molecule_id!r}")
        smiles = molecule.canonical_smiles
        formula = molecule.formula
        qed = molecule.physchem.qed
    elif proposed_smiles:
        try:
            formula = chemistry.molecular_formula(proposed_smiles)
        except chemistry.ChemistryError as exc:
            raise FixtureError(f"{plant_id}/{raw['peak_id']}: {exc}") from exc
        if declared_formula and formula != declared_formula:
            raise FixtureError(
                f"{plant_id}/{raw['peak_id']}: proposed SMILES encodes {formula}, "
                f"fixture declares {declared_formula}"
            )
        smiles = chemistry.canonical_smiles(proposed_smiles)
        qed = chemistry.describe(proposed_smiles).qed
    elif declared_formula:
        # Formula-only peak: detected, not elucidated. QED is left None rather
        # than invented - there is no structure to score.
        formula = declared_formula
    else:
        raise FixtureError(
            f"{plant_id}/{raw['peak_id']}: a peak needs molecule_id, proposed_smiles "
            "or expected_formula"
        )

    try:
        neutral_mass = chemistry.monoisotopic_mass(formula)
        mz = chemistry.mz_for_adduct(neutral_mass, raw["adduct"])
    except chemistry.ChemistryError as exc:
        raise FixtureError(f"{plant_id}/{raw['peak_id']}: {exc}") from exc

    dereplication: DereplicationMatch | None = None
    nearest = raw.get("nearest_reference")

    if verdict in (PeakVerdict.KNOWN_REDISCOVERY, PeakVerdict.AMBIGUOUS) and molecule_id:
        molecule = molecules[molecule_id]
        dereplication = DereplicationMatch(
            reference_id=molecule.molecule_id,
            name=molecule.name,
            smiles=molecule.canonical_smiles,
            molecular_formula=molecule.formula,
            exact_mass=round(chemistry.monoisotopic_mass(molecule.formula), 4),
            # The demo chromatogram is synthetic, so the observed mass IS the
            # theoretical one. Reporting 0.0 ppm is the honest value here; a
            # fabricated 1.3 ppm would be dressing it up as instrument data.
            mass_error_ppm=0.0,
            spectral_cosine=None,
            reported_in_genus=bool(raw.get("reported_in_genus", False)),
        )
    elif nearest:
        reference_formula = nearest["formula"]
        dereplication = DereplicationMatch(
            reference_id=nearest.get("molecule_id", nearest["name"]),
            name=nearest["name"],
            smiles=molecules[nearest["molecule_id"]].canonical_smiles
            if nearest.get("molecule_id") in molecules
            else "",
            molecular_formula=reference_formula,
            exact_mass=round(chemistry.monoisotopic_mass(reference_formula), 4),
            mass_error_ppm=0.0,
            spectral_cosine=None,
            reported_in_genus=bool(raw.get("reported_in_genus", False)),
        )

    return SpectralPeak(
        peak_id=raw["peak_id"],
        mz=round(mz, 4),
        retention_time_min=raw["retention_time_min"],
        intensity=raw["intensity"],
        adduct=raw["adduct"],
        putative_formula=formula,
        verdict=verdict,
        dereplication=dereplication,
        candidate_smiles=smiles,
        structure_is_proposed=bool(raw.get("structure_is_proposed", False)),
        compound_class=raw.get("compound_class")
        or (molecules[molecule_id].compound_class if molecule_id else None),
        drug_likeness_qed=qed,
        dreams_neighbors=list(raw.get("dreams_neighbors", ())),
        novelty_score=_novelty_score(verdict, has_nearest_reference=bool(nearest)),
        verdict_basis=raw.get("verdict_basis"),
    )


def _load_plants(path: Path, molecules: dict[str, DemoMolecule]) -> dict[str, DemoPlant]:
    payload = _read_json(path)
    plants: dict[str, DemoPlant] = {}

    for raw in payload["plants"]:
        peaks = tuple(
            _resolve_peak(peak, molecules, plant_id=raw["plant_id"]) for peak in raw["peaks"]
        )
        marker = next(
            (p["peak_id"] for p in raw["peaks"] if p.get("is_qbd_marker")),
            None,
        )
        plants[raw["plant_id"]] = DemoPlant(
            plant_id=raw["plant_id"],
            scientific_name=raw["scientific_name"],
            common_name_ru=raw.get("common_name_ru"),
            common_name_kk=raw.get("common_name_kk"),
            family=BotanicalFamily(raw["family"]),
            storyline=DemoStoryline(raw["storyline"]),
            storyline_headline_en=raw["storyline_headline_en"],
            storyline_headline_ru=raw["storyline_headline_ru"],
            collection_site=raw.get("collection_site"),
            plant_part=raw["plant_part"],
            extraction_solvent=raw["extraction_solvent"],
            lcms_method=raw["lcms_method"],
            instrument=raw["instrument"],
            spectra_file=raw["spectra_file"],
            curation_note=raw["curation_note"],
            peaks=peaks,
            qbd_marker_peak_id=marker,
            peak_notes={p["peak_id"]: p["note"] for p in raw["peaks"] if p.get("note")},
        )

    return plants


def _load_targets(path: Path) -> tuple[dict[str, TargetSummary], dict[str, str]]:
    payload = _read_json(path)
    limit = int(payload.get("boltz_residue_limit", 600))
    targets: dict[str, TargetSummary] = {}
    notes: dict[str, str] = {}

    sequences_dir = path.parent / "sequences"

    for raw in payload["targets"]:
        start, end = raw["residue_span"]
        length = end - start + 1
        if length > limit:
            raise FixtureError(
                f"{raw['target_id']}: construct is {length} aa, over the {limit} aa "
                "Boltz-2 guardrail. Trim the span in the fixture."
            )

        fasta = sequences_dir / f"{raw['uniprot_accession']}.fasta"
        targets[raw["target_id"]] = TargetSummary(
            target_id=raw["target_id"],
            gene_name=raw["gene_name"],
            uniprot_accession=raw["uniprot_accession"],
            protein_name=raw["protein_name"],
            domain_label=raw["domain_label"],
            residue_span=(start, end),
            sequence_length=length,
            sequence_available=fasta.is_file(),
            binding_site_residues=list(raw.get("binding_site_residues", ())),
            binding_site_source=raw.get("binding_site_source"),
            reference_pdb_ids=list(raw.get("reference_pdb_ids", ())),
            indication=raw.get("indication"),
        )
        note = " ".join(
            part for part in (raw.get("annotation_note"), raw.get("exclusion_note")) if part
        )
        if note:
            notes[raw["target_id"]] = note

    return targets, notes


@lru_cache(maxsize=4)
def load_bundle(data_dir: Path | None = None) -> DemoBundle:
    """Load every demo fixture. Cached per directory for the process lifetime."""
    directory = Path(data_dir) if data_dir else DEFAULT_DATA_DIR

    molecules = _load_molecules(directory / "molecules.json")
    plants = _load_plants(directory / "plants.json", molecules)
    targets, target_notes = _load_targets(directory / "targets.json")

    plants_payload = _read_json(directory / "plants.json")

    _log.info(
        "demo_fixtures_loaded",
        molecules=len(molecules),
        plants=len(plants),
        targets=len(targets),
        peaks=sum(len(p.peaks) for p in plants.values()),
        data_dir=str(directory),
    )

    return DemoBundle(
        molecules=molecules,
        plants=plants,
        targets=targets,
        reference_library=plants_payload.get("reference_library", "unspecified"),
        mass_tolerance_ppm=float(plants_payload.get("mass_tolerance_ppm", 5.0)),
        target_notes=target_notes,
    )


@lru_cache(maxsize=8)
def load_qbd_matrix(family: BotanicalFamily, data_dir: Path | None = None) -> tuple[QbDRow, ...]:
    """Read one Task-5 extraction matrix.

    Refuses to mix provenances: a file that contains both measured and
    synthetic rows is a file nobody can cite, so it is rejected outright.
    """
    directory = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    path = directory / "qbd" / f"task5_{family.value.lower()}.csv"
    if not path.is_file():
        raise FixtureError(
            f"missing Task-5 matrix for {family.value}: {path}. "
            "Run: uv run python apps/api/scripts/generate_qbd_dataset.py"
        )

    rows: list[QbDRow] = []
    with path.open(encoding="utf-8", newline="") as fh:
        for record in csv.DictReader(fh):
            rows.append(
                QbDRow(
                    run_id=record["run_id"],
                    method=record["method"],
                    temperature_c=float(record["temperature_c"]),
                    pressure_bar=float(record["pressure_bar"]),
                    time_min=float(record["time_min"]),
                    solvent=record["solvent"],
                    ethanol_fraction=float(record["ethanol_fraction"]),
                    solid_liquid_ratio=float(record["solid_liquid_ratio"]),
                    ultrasound_power_w=float(record["ultrasound_power_w"]),
                    co_solvent_pct=float(record["co_solvent_pct"]),
                    particle_size_mm=float(record["particle_size_mm"]),
                    ph=float(record["ph"]),
                    bioactive_mg_per_g=float(record["bioactive_mg_per_g"]),
                    yield_pct=float(record["yield_pct"]),
                    purity_pct=float(record["purity_pct"]),
                    thermal_ceiling_c=float(record["thermal_ceiling_c"]),
                    data_origin=record["data_origin"],
                )
            )

    if not rows:
        raise FixtureError(f"Task-5 matrix is empty: {path}")

    origins = {r.data_origin for r in rows}
    if len(origins) > 1:
        raise FixtureError(
            f"{path} mixes data origins {sorted(origins)}. Measured and synthetic runs "
            "must not share a matrix - the result would be uncitable."
        )

    ceilings = {r.thermal_ceiling_c for r in rows}
    if len(ceilings) > 1:
        raise FixtureError(
            f"{path} reports more than one thermal ceiling {sorted(ceilings)}. The ceiling "
            "is a property of the family's marker compound, so it must be constant down "
            "the file; two values mean two different experiments were concatenated."
        )

    return tuple(rows)


def thermal_ceiling(rows: tuple[QbDRow, ...]) -> float:
    """The degradation ceiling the matrix was measured under.

    ``load_qbd_matrix`` has already proved the column is constant, so reading the
    first row is safe. This exists so that callers which take no ceiling argument -
    the MCP tool ``get_qbd_next_experiments(plant_family, min_purity)`` above all -
    read it from the data instead of carrying their own copy of the per-family
    table. A second copy would eventually disagree with the surface it constrains.
    """
    if not rows:
        raise FixtureError("cannot read a thermal ceiling from an empty matrix")
    return rows[0].thermal_ceiling_c
