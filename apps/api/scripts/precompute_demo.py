"""Fill the demo's two caches. The only script that touches the GPU or the cloud.

    uv run python apps/api/scripts/precompute_demo.py --only admet
    uv run python apps/api/scripts/precompute_demo.py --only boltz
    uv run python apps/api/scripts/precompute_demo.py            # both

WHY THE CACHES EXIST
--------------------
The A10 cannot hold every model at once, and the hosted Boltz-2 endpoint takes
tens of seconds per complex. Neither is acceptable with a minister in the room.
So the expensive work runs once, offline, and the demo reads the result.

WHAT THIS SCRIPT WILL NOT DO
----------------------------
It never writes a cache entry it did not actually compute. If ADMET-AI is not
installed, or NGC_API_KEY is not set, or the endpoint fails, the affected entries
are simply absent - and every demo surface already handles absence honestly
(``pending_precompute: true``, endpoints reported as ``None``, Tab 3's empty
state). A fabricated cache would be indistinguishable from a real one at demo
time, which is exactly the failure mode worth paying a blank screen to avoid.

BOLTZ-2 GOES THROUGH THE SAME CODE PATH AS THE API
--------------------------------------------------
Rather than reimplementing the cache write, this calls ``cofolding.cofold`` with
``force_live=True`` - the identical function the endpoint calls. Whatever lands on
disk is therefore byte-for-byte what a live request would have produced. A second
write path would eventually drift from the first, and the drift would only show up
as a demo that behaves differently warm than cold.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.schemas.demo import AdmetCategory  # noqa: E402
from app.services.demo import chemistry, cofolding  # noqa: E402
from app.services.demo.fixtures import DemoBundle, load_bundle  # noqa: E402
from app.services.demo.providers import get_provider  # noqa: E402
from app.services.demo.providers.base import HEAVY_ATOM_LIMIT, ProviderError  # noqa: E402

# ---------------------------------------------------------------------------
# ADMET-AI
# ---------------------------------------------------------------------------

# ADMET-AI (Swanson et al., Bioinformatics 2024) predicts the TDC ADMET group
# with a Chemprop-RDKit ensemble. Its output column names are its own; the map
# below is the only place where they become our schema's endpoint names, so a
# version bump that renames a column shows up here and nowhere else.
#
# Categories follow the schema's AdmetCategory enum. `is_probability` marks the
# classification endpoints, whose value is in [0, 1] and must never be rendered
# with a unit.
ADMET_COLUMN_MAP: tuple[tuple[str, str, AdmetCategory, str | None, bool], ...] = (
    # (ADMET-AI column, our endpoint name, category, unit, is_probability)
    ("HIA_Hou", "Human intestinal absorption", AdmetCategory.ABSORPTION, None, True),
    ("Bioavailability_Ma", "Oral bioavailability", AdmetCategory.ABSORPTION, None, True),
    ("Caco2_Wang", "Caco-2 permeability", AdmetCategory.ABSORPTION, "log cm/s", False),
    ("Solubility_AqSolDB", "Aqueous solubility", AdmetCategory.ABSORPTION, "log mol/L", False),
    # fmt: off
    ("Lipophilicity_AstraZeneca", "Lipophilicity (logD7.4)",
     AdmetCategory.ABSORPTION, "logD", False),
    # fmt: on
    ("PPBR_AZ", "Plasma protein binding", AdmetCategory.DISTRIBUTION, "%", False),
    ("VDss_Lombardo", "Volume of distribution", AdmetCategory.DISTRIBUTION, "L/kg", False),
    ("BBB_Martins", "Blood-brain barrier penetration", AdmetCategory.DISTRIBUTION, None, True),
    ("CYP1A2_Veith", "CYP1A2 inhibition", AdmetCategory.METABOLISM, None, True),
    ("CYP2C9_Veith", "CYP2C9 inhibition", AdmetCategory.METABOLISM, None, True),
    ("CYP2C19_Veith", "CYP2C19 inhibition", AdmetCategory.METABOLISM, None, True),
    ("CYP2D6_Veith", "CYP2D6 inhibition", AdmetCategory.METABOLISM, None, True),
    ("CYP3A4_Veith", "CYP3A4 inhibition", AdmetCategory.METABOLISM, None, True),
    ("Half_Life_Obach", "Half-life", AdmetCategory.EXCRETION, "h", False),
    ("Clearance_Hepatocyte_AZ", "Hepatocyte clearance",
     AdmetCategory.EXCRETION, "uL/min/1e6 cells", False),
    ("Clearance_Microsome_AZ", "Microsomal clearance", AdmetCategory.EXCRETION, "mL/min/g", False),
    ("DILI", "Drug-induced liver injury", AdmetCategory.TOXICITY, None, True),
    ("hERG", "hERG channel blockade", AdmetCategory.TOXICITY, None, True),
    ("AMES", "Ames mutagenicity", AdmetCategory.TOXICITY, None, True),
    ("Carcinogens_Lagunin", "Carcinogenicity", AdmetCategory.TOXICITY, None, True),
    ("ClinTox", "Clinical trial toxicity", AdmetCategory.TOXICITY, None, True),
    ("Skin_Reaction", "Skin sensitisation", AdmetCategory.TOXICITY, None, True),
    ("LD50_Zhu", "Acute oral toxicity (LD50)", AdmetCategory.TOXICITY, "log(1/(mol/kg))", False),
)


@dataclass(slots=True)
class AdmetTargetMolecule:
    """One thing to predict: a curated compound or a proposed peak structure."""

    molecule_id: str
    smiles: str
    label: str


def _admet_worklist(bundle: DemoBundle) -> list[AdmetTargetMolecule]:
    """Everything Tab 2 can be asked about from the preloaded dossiers.

    Curated molecules are keyed by molecule_id. Proposed peak structures are
    keyed by peak_id, which is what Tab 1 hands to Tab 2 when the operator
    clicks through from a novel peak.
    """
    work: list[AdmetTargetMolecule] = []
    for molecule in bundle.molecules.values():
        work.append(
            AdmetTargetMolecule(
                molecule_id=molecule.molecule_id,
                smiles=molecule.canonical_smiles,
                label=molecule.name,
            )
        )
    for plant in bundle.plants.values():
        for peak in plant.peaks:
            if not peak.candidate_smiles:
                continue
            canonical = chemistry.canonical_smiles(peak.candidate_smiles)
            if any(w.smiles == canonical for w in work):
                continue  # the same structure under a curated id already queued
            work.append(
                AdmetTargetMolecule(
                    molecule_id=peak.peak_id,
                    smiles=canonical,
                    label=f"{plant.plant_id} peak {peak.peak_id}",
                )
            )
    return work


def _rows_from_predictions(preds: dict[str, float]) -> list[dict]:
    """Translate ADMET-AI's columns into our endpoint rows, skipping absent ones."""
    rows: list[dict] = []
    for column, name, category, unit, is_probability in ADMET_COLUMN_MAP:
        if column not in preds:
            continue
        value = preds[column]
        if value is None:
            continue
        rows.append(
            {
                "name": name,
                "category": category.value,
                "value": float(value),
                "unit": unit,
                "is_probability": is_probability,
                "source_column": column,
            }
        )
    return rows


def precompute_admet(data_dir: Path, *, force: bool, bundle: DemoBundle) -> int:
    """Run ADMET-AI over every preloaded structure. Returns an exit code."""
    try:
        from admet_ai import ADMETModel  # type: ignore[import-not-found]
    except ImportError:
        print(
            "ADMET-AI is not installed in this environment, so no ADMET cache was "
            "written.\n"
            "  Install it in the svc-admet container (it pulls torch + chemprop):\n"
            "      uv pip install admet-ai\n"
            "  Until then Tab 2 still works: it reports the RDKit alerts, the "
            "physicochemical\n"
            "  profile and a Tanimoto OOD proxy, and marks the model endpoints as "
            "pending."
        )
        return 0  # a missing optional model is not a failure of this script

    out_dir = data_dir / "precomputed" / "admet"
    out_dir.mkdir(parents=True, exist_ok=True)

    work = _admet_worklist(bundle)
    pending = [w for w in work if force or not (out_dir / f"{w.molecule_id}.json").is_file()]
    if not pending:
        print(f"ADMET: all {len(work)} structures already cached (use --force to redo).")
        return 0

    print(f"ADMET: loading ADMET-AI, then predicting {len(pending)} structures...")
    model = ADMETModel()

    smiles_list = [w.smiles for w in pending]
    started = time.perf_counter()
    frame = model.predict(smiles=smiles_list)
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    # ADMET-AI returns a pandas DataFrame indexed by the input SMILES.
    written = 0
    for item in pending:
        try:
            preds = frame.loc[item.smiles].to_dict()
        except KeyError:
            print(f"  {item.molecule_id:22s} NOT RETURNED by the model, skipping")
            continue

        rows = _rows_from_predictions(preds)
        if not rows:
            print(f"  {item.molecule_id:22s} model returned no known columns, skipping")
            continue

        payload = {
            "molecule_id": item.molecule_id,
            "label": item.label,
            "canonical_smiles": item.smiles,
            "model": "ADMET-AI (Chemprop-RDKit ensemble, TDC ADMET group)",
            "runtime_ms_for_batch": elapsed_ms,
            "endpoints": rows,
        }

        # ADMET-AI reports its own applicability domain as a DrugBank percentile
        # per endpoint, not as a single similarity. Until that is mapped onto the
        # OodAssessment schema deliberately, no "ood" key is written and the
        # service keeps using its clearly-labelled Tanimoto proxy. Writing a
        # half-understood number here would silently upgrade a proxy into a claim.
        (out_dir / f"{item.molecule_id}.json").write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
        written += 1
        print(f"  {item.molecule_id:22s} {len(rows)} endpoints")

    print(f"ADMET: wrote {written} files to {out_dir}")
    return 0


# ---------------------------------------------------------------------------
# Boltz-2
# ---------------------------------------------------------------------------


def _load_flagship_pairs(data_dir: Path) -> list[dict]:
    path = data_dir / "flagship_pairs.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    return list(payload["pairs"])


def _resolve_ligand(bundle: DemoBundle, pair: dict) -> tuple[str, str]:
    """Return (label, canonical SMILES) for a pair's ligand."""
    if molecule_id := pair.get("molecule_id"):
        molecule = bundle.molecules.get(molecule_id)
        if molecule is None:
            raise KeyError(f"flagship pair names unknown molecule_id {molecule_id!r}")
        return molecule_id, molecule.canonical_smiles

    if peak_id := pair.get("peak_id"):
        for plant in bundle.plants.values():
            for peak in plant.peaks:
                if peak.peak_id != peak_id:
                    continue
                if not peak.candidate_smiles:
                    raise ValueError(
                        f"flagship pair names peak {peak_id!r}, which has no candidate "
                        "structure - co-folding needs one"
                    )
                return peak_id, chemistry.canonical_smiles(peak.candidate_smiles)
        raise KeyError(f"flagship pair names unknown peak_id {peak_id!r}")

    raise ValueError("a flagship pair needs either molecule_id or peak_id")


def _resolve_pairs(
    bundle: DemoBundle, pairs: list[dict]
) -> tuple[list[tuple[str, str, str, str]], list[str]]:
    """Turn the flagship list into (target_id, label, canonical SMILES, cache key).

    Resolution runs before any credential check so that editing
    ``flagship_pairs.json`` can be validated on a laptop with no NGC key: a typo
    in a target_id or a peak that carries no candidate structure is reported
    either way.
    """
    resolved: list[tuple[str, str, str, str]] = []
    problems: list[str] = []

    for pair in pairs:
        target_id = pair.get("target_id", "")
        if target_id not in bundle.targets:
            problems.append(f"unknown target_id {target_id!r}")
            continue
        try:
            label, canonical = _resolve_ligand(bundle, pair)
        except (KeyError, ValueError) as exc:
            problems.append(str(exc))
            continue

        heavy = chemistry.heavy_atom_count(canonical)
        if heavy > HEAVY_ATOM_LIMIT:
            problems.append(
                f"{target_id} x {label}: {heavy} heavy atoms exceeds the "
                f"{HEAVY_ATOM_LIMIT} limit"
            )
            continue

        resolved.append((target_id, label, canonical, cofolding.cache_key(target_id, canonical)))

    return resolved, problems


async def precompute_boltz(data_dir: Path, *, force: bool, bundle: DemoBundle) -> int:
    resolved, failures = _resolve_pairs(bundle, _load_flagship_pairs(data_dir))
    total = len(resolved) + len(failures)

    if failures:
        print("Boltz: flagship_pairs.json has entries that cannot be resolved:")
        for failure in failures:
            print(f"  - {failure}")

    try:
        provider = get_provider("nim_cloud")
    except ValueError as exc:
        print(f"Boltz: {exc}")
        return 1

    if not getattr(provider, "configured", False):
        cached = sum(
            1 for _, _, _, key in resolved if cofolding.read_cache(data_dir, key) is not None
        )
        print(
            f"Boltz: {len(resolved)} pairs resolve cleanly, {cached} already on disk.\n"
            "  NGC_API_KEY is not set, so nothing new was computed.\n"
            "  Get a free key at https://build.nvidia.com and export it in the backend\n"
            "  environment only - never in frontend code, a Docker image, a log or Git.\n"
            "  Until then Tab 3 shows its honest empty state and the 'Re-Run Live\n"
            "  Inference' button reports that no provider is configured."
        )
        return 1 if failures else 0

    done = 0

    for index, (target_id, ligand_label, canonical, key) in enumerate(resolved, start=1):
        if not force and cofolding.read_cache(data_dir, key) is not None:
            print(f"[{index:2d}/{total}] {target_id:10s} x {ligand_label:16s} cached ({key})")
            done += 1
            continue

        print(f"[{index:2d}/{total}] {target_id:10s} x {ligand_label:16s} calling Boltz-2...")
        started = time.perf_counter()
        try:
            response = await cofolding.cofold(
                request_id=f"precompute-{key}",
                bundle=bundle,
                target_id=target_id,
                smiles=canonical,
                force_live=True,
                provider=provider,
                data_dir=data_dir,
            )
        except ProviderError as exc:
            failures.append(f"{target_id} x {ligand_label}: {exc}")
            print(f"         FAILED: {exc}")
            continue

        elapsed = time.perf_counter() - started
        if cofolding.read_cache(data_dir, key) is None:
            failures.append(
                f"{target_id} x {ligand_label}: the call returned but nothing was cached "
                f"({'; '.join(response.meta.notes) or 'no notes'})"
            )
            print("         RETURNED WITHOUT A STRUCTURE - nothing cached")
            continue

        ptm = response.confidence.iptm
        print(
            f"         ok in {elapsed:5.1f}s  key={key}"
            + (f"  ipTM={ptm:.3f}" if ptm is not None else "")
        )
        done += 1

    print(f"\nBoltz: {done}/{total} flagship pairs available from disk.")
    if failures:
        print("Failures (nothing was cached for these):")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    return 0


# ---------------------------------------------------------------------------


async def run(args: argparse.Namespace) -> int:
    bundle = load_bundle()
    data_dir = args.data_dir
    codes: list[int] = []

    if args.only in (None, "admet"):
        codes.append(precompute_admet(data_dir, force=args.force, bundle=bundle))
    if args.only in (None, "boltz"):
        codes.append(await precompute_boltz(data_dir, force=args.force, bundle=bundle))

    return max(codes) if codes else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=REPO_ROOT / "data" / "demo")
    parser.add_argument("--only", choices=["admet", "boltz"], default=None)
    parser.add_argument("--force", action="store_true", help="Recompute entries already cached.")
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
