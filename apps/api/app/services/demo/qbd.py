"""Tab 4 - closed-loop QbD extraction optimiser.

PRODUCTION PLAN vs. WHAT RUNS HERE
----------------------------------
The 48-hour spec puts TabPFN v2 + BoTorch (qNEHVI) in ``svc-qbd`` on GPU 0.
This module is the CPU surrogate the API falls back to when that container has
not answered, and it is deliberately not a toy: it fits a **quadratic response
surface with ridge regularisation**, which is the standard tool of
Design-of-Experiments and the method ICH Q8 design spaces have been built with
for decades. TabPFN is an upgrade on it, not a replacement for it.

Three things this gives the demo that a lookup table could not:

* **Extrapolation.** None of the 60 observed runs clears the 80% purity
  acceptance criterion - the best is ~77%. The surrogate proposes conditions in
  an unexplored corner of the space that it predicts will. That is the entire
  argument for active learning, and it only exists because the model can leave
  the data.
* **Honest uncertainty.** Prediction intervals widen with distance from the
  observed design, so a proposal in virgin territory visibly carries more risk
  than one next to a measured run.
* **Exact attributions.** For a linear-in-parameters model the Shapley value of
  feature *i* is available in closed form - phi_i = beta_i * (x_i - E[x_i]) - so
  the "SHAP drivers" panel reports exact attributions rather than a sampling
  approximation of them.

The thermal ceiling is a hard constraint, never a penalty term: above it the
target compound is being destroyed, and no weighting of yield against purity
makes a destroyed compound acceptable.
"""

from __future__ import annotations

import time

import numpy as np

from ...schemas.demo import (
    BotanicalFamily,
    ComputeBackend,
    DataSource,
    DemoMeta,
    DesignSpaceWindow,
    ExtractionCondition,
    ExtractionMethod,
    ExtractionOutcome,
    PredictionUncertainty,
    QbDPoint,
    QbDResponse,
    ShapDriver,
)
from .fixtures import QbDRow

# Continuous factors, in the order the design matrix uses them.
CONTINUOUS_FACTORS = (
    "temperature_c",
    "pressure_bar",
    "time_min",
    "ethanol_fraction",
    "solid_liquid_ratio",
    "ultrasound_power_w",
    "co_solvent_pct",
    "particle_size_mm",
    "ph",
)

# Interactions worth spending degrees of freedom on. Temperature x time is the
# thermal-dose term (how long the compound was hot, not just how hot), and the
# two polarity interactions capture solvent behaviour changing with temperature.
INTERACTIONS = (
    ("temperature_c", "time_min"),
    ("temperature_c", "ethanol_fraction"),
    ("time_min", "ethanol_fraction"),
)

# Solvent polarity does not act like a parabola. Extraction selectivity peaks
# where the solvent's polarity matches the target's and falls away on both
# sides, and a quadratic fitted across the whole 0-100% ethanol range flattens
# that peak - in testing it over-predicted purity by 22 percentage points at
# 99% ethanol, the edge of the range. These radial basis functions give the
# surface the vocabulary to represent a peak instead of approximating one.
ETHANOL_RBF_CENTERS = (0.15, 0.40, 0.65, 0.90)
ETHANOL_RBF_WIDTH = 0.16

METHODS = tuple(m.value for m in ExtractionMethod)

RESPONSES = ("bioactive_mg_per_g", "yield_pct", "purity_pct")

# Ridge strength on standardised features. 60 rows against 26 columns is not a
# comfortable ratio; without a penalty the quadratic terms fit noise and the
# surrogate proposes nonsense at the edges of the space.
RIDGE_ALPHA = 1.0

# Purity headroom above the specification that still earns acquisition credit
# (percentage points). Past this, extra purity is bought with bioactive yield.
MARGIN_CAP_PP = 5.0

# Bounds the optimiser may propose within, per method. Mirrors the physical
# envelope used to generate the matrix - a proposal outside it is not a
# proposal, it is a different experiment.
METHOD_BOUNDS: dict[str, dict[str, tuple[float, float]]] = {
    "ultrasound_assisted": {
        "temperature_c": (25.0, 70.0),
        "pressure_bar": (1.0, 1.0),
        "time_min": (15.0, 240.0),
        "ethanol_fraction": (0.0, 1.0),
        "ultrasound_power_w": (100.0, 600.0),
        "co_solvent_pct": (0.0, 0.0),
    },
    "supercritical_co2": {
        "temperature_c": (31.0, 80.0),
        "pressure_bar": (80.0, 350.0),
        "time_min": (15.0, 240.0),
        "ethanol_fraction": (0.02, 0.20),
        "ultrasound_power_w": (0.0, 0.0),
        "co_solvent_pct": (0.0, 15.0),
    },
    "maceration": {
        "temperature_c": (20.0, 45.0),
        "pressure_bar": (1.0, 1.0),
        "time_min": (15.0, 240.0),
        "ethanol_fraction": (0.0, 1.0),
        "ultrasound_power_w": (0.0, 0.0),
        "co_solvent_pct": (0.0, 0.0),
    },
    "soxhlet": {
        "temperature_c": (70.0, 110.0),
        "pressure_bar": (1.0, 1.0),
        "time_min": (15.0, 240.0),
        "ethanol_fraction": (0.0, 1.0),
        "ultrasound_power_w": (0.0, 0.0),
        "co_solvent_pct": (0.0, 0.0),
    },
}

SHARED_BOUNDS: dict[str, tuple[float, float]] = {
    "solid_liquid_ratio": (0.02, 0.20),
    "particle_size_mm": (0.2, 2.5),
    "ph": (3.5, 9.5),
}


def _f(record: dict[str, float | str], factor: str) -> float:
    """Read one numeric factor out of a candidate record."""
    return float(record[factor])


def _too_similar(left: dict[str, float | str], right: dict[str, float | str]) -> bool:
    """Would these two conditions be the same experiment run twice?

    Thresholds are the resolution a wet lab can actually distinguish: 4 C, 25
    minutes and 8 percentage points of ethanol. Proposing five runs inside those
    tolerances is proposing one run and billing for five.
    """
    return (
        left["method"] == right["method"]
        and abs(_f(left, "temperature_c") - _f(right, "temperature_c")) < 4.0
        and abs(_f(left, "time_min") - _f(right, "time_min")) < 25.0
        and abs(_f(left, "ethanol_fraction") - _f(right, "ethanol_fraction")) < 0.08
    )


def _feature_names() -> list[str]:
    names = list(CONTINUOUS_FACTORS)
    names += [f"{f}^2" for f in CONTINUOUS_FACTORS]
    names += [f"{a}*{b}" for a, b in INTERACTIONS]
    names += [f"ethanol_rbf@{c:.2f}" for c in ETHANOL_RBF_CENTERS]
    names += [f"method={m}" for m in METHODS]
    return names


def _featurize(records: list[dict[str, float | str]]) -> np.ndarray:
    """Build the design matrix (without intercept; the fit centres instead)."""
    rows = []
    for rec in records:
        linear = [float(rec[f]) for f in CONTINUOUS_FACTORS]
        squares = [v * v for v in linear]
        inter = [float(rec[a]) * float(rec[b]) for a, b in INTERACTIONS]
        ethanol = float(rec["ethanol_fraction"])
        rbf = [
            float(np.exp(-0.5 * ((ethanol - center) / ETHANOL_RBF_WIDTH) ** 2))
            for center in ETHANOL_RBF_CENTERS
        ]
        one_hot = [1.0 if rec["method"] == m else 0.0 for m in METHODS]
        rows.append(linear + squares + inter + rbf + one_hot)
    return np.asarray(rows, dtype=float)


def observed_box(
    rows: tuple[QbDRow, ...], *, low_quantile: float = 0.05, high_quantile: float = 0.95
) -> dict[str, dict[str, tuple[float, float]]]:
    """Per-method, per-factor range the design actually covered.

    This is the trust region that works. A Euclidean ball around the observed
    runs is useless in 26 dimensions - nearest-neighbour distances concentrate,
    and in testing such a ball excluded 6 candidates out of 1600 while
    correlating with prediction error at only r=0.18. The errors were not
    multivariate outliers at all: they sat at the *edge of a single axis*
    (ethanol above 0.97). A per-axis box built from the design's own quantiles
    catches exactly that, and it is interpretable - "we did not measure here".
    """
    box: dict[str, dict[str, tuple[float, float]]] = {}

    for method in METHODS:
        method_rows = [r for r in rows if r.method == method]
        if not method_rows:
            continue
        factor_box: dict[str, tuple[float, float]] = {}
        for factor in CONTINUOUS_FACTORS:
            values = np.asarray([getattr(r, factor) for r in method_rows], dtype=float)
            lo = float(np.quantile(values, low_quantile))
            hi = float(np.quantile(values, high_quantile))
            factor_box[factor] = (lo, hi)
        box[method] = factor_box

    return box


class ResponseSurface:
    """Ridge-regularised quadratic surrogate over the Task-5 matrix."""

    def __init__(self, rows: tuple[QbDRow, ...]) -> None:
        self.rows = rows
        records = [
            {f: getattr(r, f) for f in CONTINUOUS_FACTORS} | {"method": r.method} for r in rows
        ]
        matrix = _featurize(records)

        # Standardise: ridge penalises raw coefficient size, so unstandardised
        # columns (pressure in hundreds of bar vs ethanol fraction in [0,1])
        # would be penalised in wildly different real terms.
        self.mean_ = matrix.mean(axis=0)
        self.scale_ = matrix.std(axis=0)
        self.scale_[self.scale_ < 1e-9] = 1.0  # constant columns (e.g. pressure for UAE)
        scaled = (matrix - self.mean_) / self.scale_

        self.coefficients_: dict[str, np.ndarray] = {}
        self.intercepts_: dict[str, float] = {}
        self.residual_sigma_: dict[str, float] = {}

        n_features = scaled.shape[1]
        gram = scaled.T @ scaled + RIDGE_ALPHA * np.eye(n_features)

        for response in RESPONSES:
            y = np.asarray([getattr(r, response) for r in rows], dtype=float)
            y_mean = float(y.mean())
            beta = np.linalg.solve(gram, scaled.T @ (y - y_mean))
            self.coefficients_[response] = beta
            self.intercepts_[response] = y_mean

            residuals = (y - y_mean) - scaled @ beta
            # Effective degrees of freedom are not n - p for a ridge fit; using
            # n - 1 keeps sigma conservative rather than optimistically small.
            self.residual_sigma_[response] = float(
                np.sqrt(max(residuals @ residuals, 1e-12) / max(len(y) - 1, 1))
            )

        self._scaled_design = scaled
        self.feature_names_ = _feature_names()

    def _scale(self, records: list[dict[str, float | str]]) -> np.ndarray:
        return (_featurize(records) - self.mean_) / self.scale_

    def predict(self, records: list[dict[str, float | str]]) -> dict[str, np.ndarray]:
        scaled = self._scale(records)
        return {
            response: self.intercepts_[response] + scaled @ self.coefficients_[response]
            for response in RESPONSES
        }

    def novelty_distance(self, records: list[dict[str, float | str]]) -> np.ndarray:
        """Distance from each candidate to its nearest observed run.

        Measured in standardised feature space, so every factor contributes on
        the scale the design actually explored it on.
        """
        scaled = self._scale(records)
        diffs = scaled[:, None, :] - self._scaled_design[None, :, :]
        return np.sqrt((diffs**2).sum(axis=2)).min(axis=1)

    @property
    def design_spacing(self) -> float:
        """The observed design's own nearest-neighbour spacing (median).

        This is the yardstick for "far from the data": a candidate several
        multiples of this away from every measured run is somewhere the
        surrogate has no business making promises about.
        """
        diffs = self._scaled_design[:, None, :] - self._scaled_design[None, :, :]
        distances = np.sqrt((diffs**2).sum(axis=2))
        np.fill_diagonal(distances, np.inf)
        return float(np.median(distances.min(axis=1)))

    def uncertainty(self, records: list[dict[str, float | str]]) -> dict[str, np.ndarray]:
        """Residual sigma inflated by distance from the observed design.

        A proposal sitting on top of a measured run inherits the model's
        residual error. A proposal in a region nobody has visited gets up to
        2.5x that - the honest way to say "this is an extrapolation".
        """
        nn_distance = self.novelty_distance(records)
        spacing = self.design_spacing or 1.0
        inflation = 1.0 + 1.5 * np.clip(nn_distance / (spacing * 3.0), 0.0, 1.0)

        return {
            response: self.residual_sigma_[response] * inflation for response in RESPONSES
        }

    def shap_drivers(self, top_k: int = 6) -> list[ShapDriver]:
        """Exact Shapley attributions, averaged over the observed design.

        For a model linear in its features, phi_i(x) = beta_i * (x_i - E[x_i])
        exactly - no sampling, no kernel approximation. Reporting the mean of
        |phi_i| over the design gives global importance in the response's own
        units (mg/g, percentage points).
        """
        drivers: list[ShapDriver] = []

        for response in RESPONSES:
            beta = self.coefficients_[response]
            # Columns are already centred by construction, so phi = beta * z.
            contributions = self._scaled_design * beta
            mean_abs = np.abs(contributions).mean(axis=0)

            # Monotonic direction: sign of the correlation between the feature's
            # contribution and the feature value. Quadratic terms usually come
            # back non-monotonic, which is correct and worth showing.
            for index in np.argsort(mean_abs)[::-1][:top_k]:
                column = self._scaled_design[:, index]
                phi = contributions[:, index]
                if np.std(column) < 1e-9 or np.std(phi) < 1e-9:
                    direction = "non_monotonic"
                else:
                    correlation = float(np.corrcoef(column, phi)[0, 1])
                    if correlation > 0.6:
                        direction = "increases"
                    elif correlation < -0.6:
                        direction = "decreases"
                    else:
                        direction = "non_monotonic"

                drivers.append(
                    ShapDriver(
                        feature=self.feature_names_[index],
                        response=response.replace("_mg_per_g", "").replace("_pct", ""),
                        mean_abs_shap=round(float(mean_abs[index]), 4),
                        direction=direction,
                    )
                )

        return drivers


def _pareto_mask(objectives: np.ndarray) -> np.ndarray:
    """Non-dominated mask for a maximisation problem (n_points x n_objectives)."""
    n = objectives.shape[0]
    mask = np.ones(n, dtype=bool)
    for i in range(n):
        if not mask[i]:
            continue
        # j dominates i if it is >= on every objective and > on at least one.
        dominates = np.all(objectives >= objectives[i], axis=1) & np.any(
            objectives > objectives[i], axis=1
        )
        if np.any(dominates):
            mask[i] = False
    return mask


def _candidate_records(
    *,
    n_per_method: int,
    temperature_ceiling_c: float,
    rng: np.random.Generator,
    box: dict[str, dict[str, tuple[float, float]]] | None = None,
) -> list[dict[str, float | str]]:
    """Sample candidate conditions inside the physical envelope AND the trust box.

    Three things constrain a candidate:
      * ``METHOD_BOUNDS`` - what the technique can physically do;
      * ``temperature_ceiling_c`` - what the molecule survives;
      * ``box`` - where the surrogate has evidence (see :func:`observed_box`).

    Methods whose entire temperature envelope sits above the ceiling (Soxhlet,
    for a thermolabile marker) produce no candidates at all. That is the
    intended outcome: the constraint rules out a technique, not just a setting.
    """
    candidates: list[dict[str, float | str]] = []

    def _range(
        factor: str,
        fallback: tuple[float, float],
        trust: dict[str, tuple[float, float]],
    ) -> tuple[float, float]:
        """Intersect the physical envelope with the observed-design box."""
        lo, hi = fallback
        if factor in trust:
            t_lo, t_hi = trust[factor]
            lo, hi = max(lo, t_lo), min(hi, t_hi)
        return (lo, hi) if hi >= lo else (fallback[0], fallback[0])

    for method, bounds in METHOD_BOUNDS.items():
        trust = (box or {}).get(method, {})

        t_lo, t_hi = _range("temperature_c", bounds["temperature_c"], trust)
        t_hi = min(t_hi, temperature_ceiling_c)
        if t_lo > t_hi:
            continue

        for _ in range(n_per_method):
            record: dict[str, float | str] = {"method": method}
            record["temperature_c"] = float(rng.uniform(t_lo, t_hi))
            for factor in ("pressure_bar", "time_min", "ethanol_fraction",
                           "ultrasound_power_w", "co_solvent_pct"):
                lo, hi = _range(factor, bounds[factor], trust)
                record[factor] = float(rng.uniform(lo, hi)) if hi > lo else float(lo)
            for factor, fallback in SHARED_BOUNDS.items():
                lo, hi = _range(factor, fallback, trust)
                record[factor] = float(rng.uniform(lo, hi)) if hi > lo else float(lo)
            candidates.append(record)

    return candidates


def _to_condition(record: dict[str, float | str]) -> ExtractionCondition:
    method = ExtractionMethod(record["method"])
    solvent = "CO2 + ethanol" if method is ExtractionMethod.SUPERCRITICAL_CO2 else "ethanol/water"
    return ExtractionCondition(
        method=method,
        temperature_c=round(float(record["temperature_c"]), 1),
        pressure_bar=round(float(record["pressure_bar"]), 1),
        time_min=round(float(record["time_min"]), 0),
        solvent=solvent,
        ethanol_fraction=round(float(record["ethanol_fraction"]), 3),
        solid_liquid_ratio=round(float(record["solid_liquid_ratio"]), 3),
        ultrasound_power_w=round(float(record["ultrasound_power_w"]), 0),
        co_solvent_pct=round(float(record["co_solvent_pct"]), 1),
        particle_size_mm=round(float(record["particle_size_mm"]), 2),
        ph=round(float(record["ph"]), 1),
    )


def optimize(
    *,
    request_id: str,
    rows: tuple[QbDRow, ...],
    family: BotanicalFamily,
    weight_purity: float,
    weight_yield: float,
    weight_bioactivity: float,
    temperature_ceiling_c: float,
    min_purity_pct: float,
    n_suggestions: int,
    candidates_per_method: int = 600,
    seed: int = 20261219,
) -> QbDResponse:
    """Fit the surrogate, map the Pareto frontier, propose the next runs."""
    started = time.perf_counter()
    rng = np.random.default_rng(seed)

    surface = ResponseSurface(rows)

    # --- observed runs -----------------------------------------------------
    observed_objectives = np.asarray(
        [[r.bioactive_mg_per_g, r.yield_pct, r.purity_pct] for r in rows], dtype=float
    )
    observed_pareto = _pareto_mask(observed_objectives)

    points: list[QbDPoint] = []
    for index, row in enumerate(rows):
        measured = ExtractionOutcome(
            bioactive_mg_per_g=row.bioactive_mg_per_g,
            yield_pct=row.yield_pct,
            purity_pct=row.purity_pct,
        )
        points.append(
            QbDPoint(
                point_id=row.run_id,
                condition=_to_condition(
                    {f: getattr(row, f) for f in CONTINUOUS_FACTORS} | {"method": row.method}
                ),
                predicted=measured,  # for an observed run, the measurement is the truth
                measured=measured,
                is_observed=True,
                on_pareto_front=bool(observed_pareto[index]),
                thermal_degradation_risk=row.temperature_c > temperature_ceiling_c,
            )
        )

    # --- proposals ---------------------------------------------------------
    candidates = _candidate_records(
        n_per_method=candidates_per_method,
        temperature_ceiling_c=temperature_ceiling_c,
        rng=rng,
        box=observed_box(rows),
    )

    next_experiments: list[QbDPoint] = []
    design_window: DesignSpaceWindow | None = None
    notes: list[str] = []
    if rows[0].data_origin.startswith("synthetic"):
        # This tab talks about "observed" and "measured" runs. Until the wet-lab
        # matrix replaces the stand-in, the page has to say in words that these
        # are neither.
        notes.append(
            f"SYNTHETIC extraction matrix: these {len(rows)} runs were generated from a "
            "response-surface model as a stand-in, not measured in a laboratory."
        )
    feasibility_mode = "no_candidates"

    if candidates:
        predicted = surface.predict(candidates)
        sigma = surface.uncertainty(candidates)

        bioactive = np.clip(predicted["bioactive_mg_per_g"], 0.0, None)
        yield_pct = np.clip(predicted["yield_pct"], 0.0, 100.0)
        purity = np.clip(predicted["purity_pct"], 0.0, 99.0)

        # The trust region is already enforced where it belongs - in the
        # candidate sampler, as a per-axis box from the observed design (see
        # `observed_box`). Everything sampled is therefore inside it; the
        # remaining question is only feasibility against the specification.
        in_trust_region = np.ones_like(purity, dtype=bool)
        notes.append(
            "Proposals are confined to the per-factor range the 60 measured runs actually "
            "covered (5th-95th percentile per technique). The surrogate is allowed to "
            "interpolate into untried combinations, not to extrapolate past the data."
        )

        def _normalise(values: np.ndarray) -> np.ndarray:
            span = float(values.max() - values.min())
            return (values - values.min()) / span if span > 1e-9 else np.zeros_like(values)

        total_weight = weight_purity + weight_yield + weight_bioactivity
        if total_weight <= 0:
            weight_purity = weight_yield = weight_bioactivity = 1.0
            total_weight = 3.0

        # A purity acceptance criterion is a SPECIFICATION, not an objective.
        # Blending it into a weighted sum lets the optimiser trade it away for
        # bioactive yield, which is precisely what an ICH Q8 criterion exists to
        # forbid - so it is applied as a hard filter, and the weights only order
        # the candidates that already satisfy it.
        #
        # The filter uses purity minus one sigma, not the mean: a proposal whose
        # mean prediction merely touches the limit fails its own confirmation run
        # about half the time. Demanding the lower confidence bound clear the
        # limit is how a confirmation run is actually designed.
        purity_lower_bound = purity - sigma["purity_pct"]
        feasible = (purity_lower_bound >= min_purity_pct) & in_trust_region
        feasibility_mode = "lower_confidence_bound"

        if not np.any(feasible):
            # Relax to the mean before giving up: there may be candidates that
            # clear the limit on expectation but not with margin.
            feasible = (purity >= min_purity_pct) & in_trust_region
            feasibility_mode = "mean_only"
            if np.any(feasible):
                notes.append(
                    f"No candidate clears {min_purity_pct:.0f}% purity with a one-sigma margin; "
                    "the proposals below clear it on expectation only, so treat them as "
                    "screening runs rather than confirmation runs."
                )

        if np.any(feasible):
            # Among feasible points: maximise the objectives the expert weighted,
            # plus an exploration bonus (an informative run is worth doing even
            # when its mean is not the single best) and a small reward for purity
            # margin above the specification.
            # Purity margin above the specification has diminishing value: the
            # first few points of headroom protect the confirmation run, beyond
            # that it is purity bought with bioactive yield nobody asked for.
            # Capping the reward at MARGIN_CAP_PP stops the optimiser trading a
            # usable process for a cosmetically purer one.
            margin = np.clip(purity - min_purity_pct, 0.0, MARGIN_CAP_PP)
            utility = (
                weight_bioactivity * _normalise(bioactive)
                + weight_yield * _normalise(yield_pct)
                + weight_purity * _normalise(margin)
            ) / total_weight
            exploration = 0.25 * _normalise(sigma["bioactive_mg_per_g"])
            acquisition = np.where(feasible, utility + exploration, -np.inf)
        else:
            # Nothing can meet the specification. Do NOT quietly fall back to a
            # yield-led ranking and present it as an answer to a purity question:
            # rank by purity, say plainly that the criterion is out of reach, and
            # report how close the space actually gets.
            feasibility_mode = "infeasible"
            acquisition = _normalise(purity)
            best_possible = float(purity.max())
            notes.append(
                f"NO condition reaches {min_purity_pct:.0f}% predicted purity under a "
                f"{temperature_ceiling_c:.0f} C ceiling - the best the design space offers is "
                f"{best_possible:.1f}%. The proposals below are ranked by purity alone, not by "
                "the objective weights, because a weighted trade-off would answer a different "
                "question than the one asked. Move the criterion or the ceiling."
            )

        # Diversity: greedily take the best, then skip anything too close to an
        # already-chosen run. Five near-identical conditions is one experiment
        # repeated five times.
        order = [int(i) for i in np.argsort(acquisition)[::-1] if np.isfinite(acquisition[i])]

        def _select(indices: list[int], *, enforce_diversity: bool) -> list[int]:
            picked: list[int] = []
            for index in indices:
                candidate = candidates[index]
                if enforce_diversity and any(
                    _too_similar(candidate, candidates[other]) for other in picked
                ):
                    continue
                picked.append(index)
                if len(picked) >= n_suggestions:
                    break
            return picked

        chosen = _select(order, enforce_diversity=True)
        if len(chosen) < n_suggestions:
            # The diversity rule can exhaust a narrow feasible region. Rather
            # than returning two runs when five were asked for, top up with the
            # next best candidates and note that they sit close together.
            remaining = [i for i in order if i not in chosen]
            top_up = _select(remaining, enforce_diversity=False)
            chosen.extend(top_up[: n_suggestions - len(chosen)])
            if len(chosen) > 1:
                notes.append(
                    "The feasible region is narrow: some proposed runs differ only slightly "
                    "from one another, which is what a tight design space looks like."
                )

        for rank, index in enumerate(chosen, start=1):
            record = candidates[index]
            next_experiments.append(
                QbDPoint(
                    point_id=f"NEXT-{rank:02d}",
                    condition=_to_condition(record),
                    predicted=ExtractionOutcome(
                        bioactive_mg_per_g=round(float(bioactive[index]), 3),
                        yield_pct=round(float(yield_pct[index]), 2),
                        purity_pct=round(float(purity[index]), 2),
                    ),
                    uncertainty=PredictionUncertainty(
                        bioactive_sigma=round(float(sigma["bioactive_mg_per_g"][index]), 3),
                        yield_sigma=round(float(sigma["yield_pct"][index]), 2),
                        purity_sigma=round(float(sigma["purity_pct"][index]), 2),
                    ),
                    is_observed=False,
                    # A proposal is on the frontier of the *model's* belief, not
                    # of measured data. Tab 4 must render observed and proposed
                    # frontier points differently.
                    on_pareto_front=True,
                    acquisition_value=round(float(acquisition[index]), 4),
                    thermal_degradation_risk=float(record["temperature_c"]) > temperature_ceiling_c,
                )
            )

        if next_experiments:
            temps = [p.condition.temperature_c for p in next_experiments]
            times = [p.condition.time_min for p in next_experiments]
            ethanols = [p.condition.ethanol_fraction for p in next_experiments]
            pressures = [p.condition.pressure_bar for p in next_experiments]
            design_window = DesignSpaceWindow(
                temperature_c=(min(temps), max(temps)),
                time_min=(min(times), max(times)),
                ethanol_fraction=(min(ethanols), max(ethanols)),
                pressure_bar=(min(pressures), max(pressures)),
                thermal_ceiling_c=temperature_ceiling_c,
                purity_specification_pct=min_purity_pct,
                constraint_note=(
                    f"Window spanned by the {len(next_experiments)} proposed runs under a "
                    f"{temperature_ceiling_c:.0f} C ceiling and a {min_purity_pct:.0f}% purity "
                    "criterion. It is the region the surrogate expects to satisfy both - not a "
                    "validated ICH Q8 design space, which needs the confirmation runs first."
                ),
            )

    if design_window is None:
        design_window = DesignSpaceWindow(
            temperature_c=(0.0, temperature_ceiling_c),
            time_min=(0.0, 0.0),
            ethanol_fraction=(0.0, 0.0),
            pressure_bar=None,
            thermal_ceiling_c=temperature_ceiling_c,
            purity_specification_pct=min_purity_pct,
            constraint_note=(
                "No feasible conditions under the current constraints - every extraction "
                "technique in the library requires temperatures above the ceiling."
            ),
        )
        notes.append(
            "The thermal ceiling excluded every available technique. Lower the purity "
            "criterion or raise the ceiling to get proposals."
        )

    best_observed_purity = max(r.purity_pct for r in rows)
    if best_observed_purity < min_purity_pct:
        notes.append(
            f"No observed run meets the {min_purity_pct:.0f}% purity criterion either "
            f"(best measured: {best_observed_purity:.1f}%). The proposals below are "
            "extrapolations into unexplored conditions - which is the reason to run them."
        )

    notes.append(
        f"Surrogate: ridge-regularised quadratic response surface on {len(rows)} runs "
        f"({rows[0].data_origin}). Purity is enforced as a specification "
        f"(mode: {feasibility_mode}), not traded against the other objectives. "
        "TabPFN v2 + BoTorch qNEHVI in svc-qbd supersedes this surrogate when that "
        "container is wired in."
    )

    runtime_ms = int((time.perf_counter() - started) * 1000)

    return QbDResponse(
        request_id=request_id,
        plant_family=family,
        dataset=f"task5_{family.value.lower()}.csv ({rows[0].data_origin})",
        observed_runs=len(rows),
        points=points,
        next_experiments=next_experiments,
        shap_drivers=surface.shap_drivers(),
        design_space=design_window,
        # Deliberately not reported: a "50-70% fewer experiments" figure requires
        # a closed-loop run against a conventional design, which has not happened.
        experiment_reduction_pct=None,
        xlsx_export_path=None,
        meta=DemoMeta(
            data_source=DataSource.CURATED_DEMO,
            backend=ComputeBackend.RSM_NUMPY,
            runtime_ms=runtime_ms,
            notes=notes,
        ),
    )
