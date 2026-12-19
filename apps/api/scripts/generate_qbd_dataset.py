"""Generate the Task-5 extraction matrices that back Tab 4 of the demo.

Run:  uv run python apps/api/scripts/generate_qbd_dataset.py

WHAT THIS IS, PRECISELY
-----------------------
The real Task 5 is 60 wet-lab extraction runs from KazNMU. We do not have that
Excel file yet, so this script writes a **synthetic stand-in** with the same
shape (60 rows x 10 factors x 3 responses) from an explicit response surface.
Every row it writes carries ``data_origin=synthetic_rsm_v1``; the loader refuses
to silently mix synthetic and measured rows, and the UI shows the origin.

When the real matrix arrives, drop it at ``data/demo/qbd/task5_<family>.csv``
with ``data_origin=kaznmu_measured`` and delete nothing else - the service reads
whichever file is there.

THE RESPONSE SURFACE (and why it is shaped like this)
-----------------------------------------------------
Three responses that genuinely fight each other - without that conflict a
"Pareto frontier" is theatre:

* ``bioactive_mg_per_g`` - what we actually want. Rises with time and with
  solvent polarity near the compound's own, then falls off a cliff above the
  family's thermal ceiling. Ingenane and guaianolide-type terpenoids really do
  degrade thermally; the cliff is the point of the whole tab.
* ``yield_pct`` - total extracted mass. Rises monotonically with temperature,
  time and aggression. This is the trap: the hottest run looks best on yield.
* ``purity_pct`` - HPLC purity of the marker in the recovered extract after the
  standard clean-up step. This is a *selectivity* response, not simply
  bioactive/yield: it falls exactly where yield rises, because heat and long
  contact pull co-extractives (chlorophyll, waxes, tannins) along with the
  target. Defined this way it reaches the 80-95% band that the Task-5
  acceptance criterion (``min_purity=80``) is written against - a purity
  definition that tops out at 17% would make that criterion unsatisfiable and
  Tab 4 would hand the expert an empty list.

So "maximise yield" and "maximise purity" point in opposite directions, and the
thermal ceiling cuts the attractive corner off the design space. That is a real
QbD problem rather than a decorated scatter plot.

Noise is heteroscedastic: replicate error grows with temperature, which is what
makes the uncertainty bands in Tab 4 non-uniform and worth looking at.

CALIBRATION, STATED OPENLY
--------------------------
The method ``selectivity`` constants and each family's ``optimal_ethanol`` are
calibrated so that the Task-5 acceptance criterion (80% purity) is **reachable
but only in a narrow, unexplored corner** of the space. That calibration is a
demo-design decision and it is deliberate in both directions: if no condition
can reach 80%, the optimiser has nothing to demonstrate and Tab 4 hands the
expert an empty list; if most conditions reach it, there was never a problem to
optimise. ``scripts/validate_qbd_loop.py`` checks the consequence that actually
matters - whether the surrogate's proposals, scored by this ground truth,
really beat the 60 observed runs.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

# Families and the thermal ceiling of their marker compound class.
# The ceiling is the single most important number in this file: it is the red
# zone in the UI and the hard constraint in the optimiser.
FAMILY_PROFILES: dict[str, dict[str, float | str]] = {
    "Euphorbiaceae": {
        "marker_class": "ingenane-type diterpene",
        "thermal_ceiling_c": 70.0,
        # Lipophilic diterpene: the polarity optimum has to sit inside the
        # supercritical-CO2 co-solvent envelope (<=0.20 ethanol), otherwise the
        # technique that is right for this compound class can never reach its
        # own optimum and the acceptance criterion becomes unsatisfiable.
        "optimal_ethanol": 0.12,
        "preferred_method": "supercritical_co2",
        "base_bioactive": 4.2,
    },
    "Asteraceae": {
        "marker_class": "sesquiterpene lactone (guaianolide)",
        "thermal_ceiling_c": 75.0,
        "optimal_ethanol": 0.60,
        "preferred_method": "ultrasound_assisted",
        "base_bioactive": 6.8,
    },
    "Lamiaceae": {
        "marker_class": "phenolic acid ester",
        "thermal_ceiling_c": 80.0,
        "optimal_ethanol": 0.55,
        "preferred_method": "ultrasound_assisted",
        "base_bioactive": 11.5,
    },
    "Apiaceae": {
        "marker_class": "prenylated coumarin",
        "thermal_ceiling_c": 85.0,
        "optimal_ethanol": 0.75,
        "preferred_method": "soxhlet",
        "base_bioactive": 5.1,
    },
}

METHODS = ["ultrasound_assisted", "supercritical_co2", "maceration", "soxhlet"]

# Method-specific efficiency multipliers and the floor/ceiling each technique
# imposes on temperature. Soxhlet boils by definition, which is why it wins on
# yield and loses on anything thermolabile.
METHOD_TRAITS: dict[str, dict[str, float]] = {
    "ultrasound_assisted": {
        "efficiency": 1.00, "t_lo": 25.0, "t_hi": 70.0, "yield_bias": 1.00, "selectivity": 0.88
    },
    "supercritical_co2": {
        "efficiency": 0.92, "t_lo": 31.0, "t_hi": 80.0, "yield_bias": 0.78, "selectivity": 0.95
    },
    "maceration": {
        "efficiency": 0.65, "t_lo": 20.0, "t_hi": 45.0, "yield_bias": 0.72, "selectivity": 0.80
    },
    # Soxhlet boils the matrix for hours: maximum total mass, minimum selectivity.
    "soxhlet": {
        "efficiency": 0.88, "t_lo": 70.0, "t_hi": 110.0, "yield_bias": 1.35, "selectivity": 0.55
    },
}


@dataclass(frozen=True)
class Row:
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


def _latin_hypercube(n: int, dims: int, rng: np.random.Generator) -> np.ndarray:
    """Space-filling design in [0, 1)^dims.

    A plain uniform sample of 60 points in 10 dimensions leaves large voids; LHS
    stratifies each axis so every factor is actually exercised across its range.
    That matters for a 60-row matrix meant to train a surrogate.
    """
    cut = np.arange(n) / n
    out = np.empty((n, dims))
    for d in range(dims):
        out[:, d] = rng.permutation(cut + rng.random(n) / n)
    return out


def _bioactive(
    *,
    profile: dict[str, float | str],
    method: str,
    temperature_c: float,
    time_min: float,
    ethanol_fraction: float,
    ultrasound_power_w: float,
    co_solvent_pct: float,
    particle_size_mm: float,
) -> float:
    """mg of target compound per g of dry plant material."""
    ceiling = float(profile["thermal_ceiling_c"])
    base = float(profile["base_bioactive"])
    traits = METHOD_TRAITS[method]

    # Mass transfer improves with temperature - until it does not. Below the
    # ceiling: mild Arrhenius-like gain. Above it: exponential loss, because
    # the molecule we are measuring is the one being destroyed.
    if temperature_c <= ceiling:
        thermal = 1.0 + 0.012 * (temperature_c - 25.0)
    else:
        thermal = (1.0 + 0.012 * (ceiling - 25.0)) * math.exp(
            -0.055 * (temperature_c - ceiling)
        )

    # Solvent match: Gaussian around the compound class's optimal polarity.
    polarity = math.exp(-0.5 * ((ethanol_fraction - float(profile["optimal_ethanol"])) / 0.18) ** 2)

    # Diffusion saturates - doubling a 3-hour extraction buys very little.
    kinetics = 1.0 - math.exp(-time_min / 55.0)

    # Cavitation helps only where the method uses it.
    sonication = 1.0 + (
        0.22 * ultrasound_power_w / 600.0 if method == "ultrasound_assisted" else 0.0
    )

    # Smaller particles -> shorter diffusion path.
    granulometry = 1.0 + 0.18 * (1.0 - particle_size_mm / 3.0)

    # Co-solvent matters for CO2 only: pure CO2 is too non-polar on its own.
    cosolvent = 1.0 + (
        0.30 * min(co_solvent_pct, 10.0) / 10.0 if method == "supercritical_co2" else 0.0
    )

    bonus = 1.08 if method == profile["preferred_method"] else 1.0

    return (
        base
        * traits["efficiency"]
        * thermal
        * (0.35 + 0.65 * polarity)
        * kinetics
        * sonication
        * granulometry
        * cosolvent
        * bonus
    )


def _total_yield(
    *,
    method: str,
    temperature_c: float,
    time_min: float,
    ethanol_fraction: float,
    solid_liquid_ratio: float,
) -> float:
    """Total extract as % of dry mass - the number that rewards brute force."""
    traits = METHOD_TRAITS[method]
    thermal = 1.0 + 0.016 * (temperature_c - 25.0)  # no cliff: co-extractives do not care
    kinetics = 1.0 - math.exp(-time_min / 70.0)
    # Hydroalcoholic mixtures pull the most total mass (sugars + phenolics + lipids).
    solvent_breadth = 0.55 + 0.45 * math.exp(-0.5 * ((ethanol_fraction - 0.5) / 0.3) ** 2)
    dilution = 1.0 + 0.25 * (1.0 - min(solid_liquid_ratio, 0.2) / 0.2)
    raw = 0.085 * traits["yield_bias"] * thermal * kinetics * solvent_breadth * dilution
    return 100.0 * min(0.42, raw)


def _purity(
    *,
    profile: dict[str, float | str],
    method: str,
    temperature_c: float,
    time_min: float,
    ethanol_fraction: float,
) -> float:
    """HPLC purity (%) of the marker in the recovered extract.

    Selectivity, not concentration: a gentle, well-matched extraction brings out
    the target and leaves the chlorophyll behind, while a hot Soxhlet run brings
    out everything. ``MAX_ACHIEVABLE`` caps it below 100 because no single
    extraction step delivers an analytically pure compound.
    """
    MAX_ACHIEVABLE = 97.0
    traits = METHOD_TRAITS[method]

    # Each 10 C above ambient costs ~4% relative selectivity: co-extractive
    # solubility rises faster than the target's.
    thermal_penalty = max(0.35, 1.0 - 0.004 * (temperature_c - 25.0))
    # Long contact keeps dissolving the matrix after the target is exhausted.
    time_penalty = max(0.70, 1.0 - 0.0008 * time_min)
    # Polarity match is sharper for purity than for recovery: getting it wrong
    # costs selectivity first.
    polarity = math.exp(-0.5 * ((ethanol_fraction - float(profile["optimal_ethanol"])) / 0.22) ** 2)

    return (
        MAX_ACHIEVABLE
        * traits["selectivity"]
        * thermal_penalty
        * time_penalty
        * (0.55 + 0.45 * polarity)
    )


def generate_family(family: str, *, n_rows: int, seed: int | None = None) -> list[Row]:
    profile = FAMILY_PROFILES[family]
    # Seed derived from the family name: regenerating the file never changes it,
    # and two families never share a design.
    if seed is None:
        seed = int(hashlib.sha256(family.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)

    design = _latin_hypercube(n_rows, 9, rng)
    rows: list[Row] = []

    for i in range(n_rows):
        u = design[i]
        # Methods are assigned round-robin so all four appear in balanced counts
        # rather than at the mercy of the RNG.
        method = METHODS[i % len(METHODS)]
        traits = METHOD_TRAITS[method]

        temperature_c = round(traits["t_lo"] + u[0] * (traits["t_hi"] - traits["t_lo"]), 1)
        pressure_bar = (
            round(80.0 + u[1] * 270.0, 1) if method == "supercritical_co2" else 1.0
        )
        time_min = round(15.0 + u[2] * 225.0, 0)
        ethanol_fraction = (
            round(0.02 + u[3] * 0.18, 3) if method == "supercritical_co2" else round(u[3], 3)
        )
        solid_liquid_ratio = round(0.02 + u[4] * 0.18, 3)
        ultrasound_power_w = (
            round(100.0 + u[5] * 500.0, 0) if method == "ultrasound_assisted" else 0.0
        )
        co_solvent_pct = round(u[6] * 15.0, 1) if method == "supercritical_co2" else 0.0
        particle_size_mm = round(0.2 + u[7] * 2.3, 2)
        ph = round(3.5 + u[8] * 6.0, 1)
        solvent = "CO2 + ethanol" if method == "supercritical_co2" else "ethanol/water"

        bioactive = _bioactive(
            profile=profile,
            method=method,
            temperature_c=temperature_c,
            time_min=time_min,
            ethanol_fraction=ethanol_fraction,
            ultrasound_power_w=ultrasound_power_w,
            co_solvent_pct=co_solvent_pct,
            particle_size_mm=particle_size_mm,
        )
        total_yield = _total_yield(
            method=method,
            temperature_c=temperature_c,
            time_min=time_min,
            ethanol_fraction=ethanol_fraction,
            solid_liquid_ratio=solid_liquid_ratio,
        )

        # Replicate error grows with temperature: hot runs are less reproducible.
        noise_scale = 0.04 + 0.0012 * max(0.0, temperature_c - 40.0)
        bioactive = max(0.0, bioactive * (1.0 + rng.normal(0.0, noise_scale)))
        total_yield = max(0.5, total_yield * (1.0 + rng.normal(0.0, noise_scale * 0.6)))

        purity = _purity(
            profile=profile,
            method=method,
            temperature_c=temperature_c,
            time_min=time_min,
            ethanol_fraction=ethanol_fraction,
        )
        purity = float(np.clip(purity * (1.0 + rng.normal(0.0, 0.035)), 0.0, 99.0))

        rows.append(
            Row(
                run_id=f"{family[:3].upper()}-R{i + 1:02d}",
                method=method,
                temperature_c=temperature_c,
                pressure_bar=pressure_bar,
                time_min=time_min,
                solvent=solvent,
                ethanol_fraction=ethanol_fraction,
                solid_liquid_ratio=solid_liquid_ratio,
                ultrasound_power_w=ultrasound_power_w,
                co_solvent_pct=co_solvent_pct,
                particle_size_mm=particle_size_mm,
                ph=ph,
                bioactive_mg_per_g=round(bioactive, 3),
                yield_pct=round(total_yield, 2),
                purity_pct=round(purity, 2),
                # Constant down the file: the ceiling is a property of the marker
                # compound class, not of a run. It travels with the data because
                # it is what shaped the data - a consumer that had to look it up
                # elsewhere could silently apply a different number than the one
                # the response surface was built under.
                thermal_ceiling_c=float(profile["thermal_ceiling_c"]),
                data_origin="synthetic_rsm_v1",
            )
        )

    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/demo/qbd"),
        help="Directory for the generated CSV matrices.",
    )
    parser.add_argument("--rows", type=int, default=60, help="Runs per family (Task 5 uses 60).")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)

    for family in FAMILY_PROFILES:
        rows = generate_family(family, n_rows=args.rows)
        path = args.out_dir / f"task5_{family.lower()}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(asdict(rows[0]).keys()))
            writer.writeheader()
            writer.writerows(asdict(r) for r in rows)

        best = max(rows, key=lambda r: r.bioactive_mg_per_g)
        hottest = max(rows, key=lambda r: r.temperature_c)
        print(
            f"{family:16s} -> {path}  n={len(rows)}  "
            f"best bioactive {best.bioactive_mg_per_g:6.2f} mg/g at {best.temperature_c:5.1f} C "
            f"(purity {best.purity_pct:5.1f}%) | hottest run {hottest.temperature_c:5.1f} C "
            f"gives {hottest.bioactive_mg_per_g:5.2f} mg/g at {hottest.yield_pct:5.1f}% yield"
        )


if __name__ == "__main__":
    main()
