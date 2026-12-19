"""Does the Tab-4 optimiser actually work? Check it against ground truth.

Run:  uv run python apps/api/scripts/validate_qbd_loop.py

We own the function that generated the Task-5 matrices, so we can do what a wet
lab cannot do in an afternoon: take the surrogate's proposed conditions, score
them with the *true* response surface, and see whether the loop earned its
claim. Two numbers decide it:

* **Prediction error** - how far the surrogate's predicted purity/bioactivity
  sits from the truth at the proposed points. This is extrapolation error, the
  hard case, measured outside the observed design.
* **Improvement over the observed best** - whether the proposed runs actually
  beat the best of the 60 measured runs on the objective the expert asked for.

If the proposals do not beat the data, the "closed-loop active learning" claim
in Tab 4 is not supportable and the demo must not make it. Printing that
outcome is the point of this script: it is a test that is allowed to fail.
"""

from __future__ import annotations

import argparse
import statistics as stats
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.schemas.demo import BotanicalFamily, QbDPoint  # noqa: E402
from app.services.demo import qbd  # noqa: E402
from app.services.demo.fixtures import load_qbd_matrix  # noqa: E402
from generate_qbd_dataset import (  # noqa: E402
    FAMILY_PROFILES,
    _bioactive,
    _purity,
    _total_yield,
)


def ground_truth(point: QbDPoint, family: str) -> dict[str, float]:
    """Score a proposed condition with the generator's own response surface."""
    profile = FAMILY_PROFILES[family]
    condition = point.condition
    method = condition.method.value

    bioactive = _bioactive(
        profile=profile,
        method=method,
        temperature_c=condition.temperature_c,
        time_min=condition.time_min,
        ethanol_fraction=condition.ethanol_fraction,
        ultrasound_power_w=condition.ultrasound_power_w,
        co_solvent_pct=condition.co_solvent_pct,
        particle_size_mm=condition.particle_size_mm,
    )
    total_yield = _total_yield(
        method=method,
        temperature_c=condition.temperature_c,
        time_min=condition.time_min,
        ethanol_fraction=condition.ethanol_fraction,
        solid_liquid_ratio=condition.solid_liquid_ratio,
    )
    purity = _purity(
        profile=profile,
        method=method,
        temperature_c=condition.temperature_c,
        time_min=condition.time_min,
        ethanol_fraction=condition.ethanol_fraction,
    )
    return {"bioactive": bioactive, "yield": total_yield, "purity": purity}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-purity", type=float, default=80.0)
    parser.add_argument("--suggestions", type=int, default=5)
    args = parser.parse_args()

    failures: list[str] = []

    for family_name in FAMILY_PROFILES:
        family = BotanicalFamily(family_name)
        rows = load_qbd_matrix(family)
        ceiling = float(FAMILY_PROFILES[family_name]["thermal_ceiling_c"])

        result = qbd.optimize(
            request_id="validate",
            rows=rows,
            family=family,
            # Purity-led, as the Task-5 acceptance criterion is a purity bar.
            weight_purity=1.0,
            weight_yield=0.3,
            weight_bioactivity=0.8,
            temperature_ceiling_c=ceiling,
            min_purity_pct=args.min_purity,
            n_suggestions=args.suggestions,
        )

        observed_best_purity = max(r.purity_pct for r in rows)
        observed_best_bioactive = max(r.bioactive_mg_per_g for r in rows)
        # Best observed run that also satisfies the purity bar - the realistic
        # baseline, since a 10 mg/g run at 40% purity is not a usable process.
        qualifying = [r for r in rows if r.purity_pct >= args.min_purity]
        baseline_bioactive = (
            max(r.bioactive_mg_per_g for r in qualifying) if qualifying else None
        )

        print(
            f"\n=== {family_name} (ceiling {ceiling:.0f} C, "
            f"criterion {args.min_purity:.0f}% purity)"
        )
        print(
            f"  observed: best purity {observed_best_purity:5.1f}%, "
            f"best bioactive {observed_best_bioactive:5.2f} mg/g, "
            f"runs meeting criterion: {len(qualifying)}/{len(rows)}"
        )

        if not result.next_experiments:
            failures.append(f"{family_name}: optimiser proposed nothing")
            print("  PROPOSALS: none")
            continue

        purity_errors: list[float] = []
        bioactive_errors: list[float] = []
        truths = []

        print("  proposals scored against ground truth:")
        for point in result.next_experiments:
            truth = ground_truth(point, family_name)
            truths.append(truth)
            purity_errors.append(abs(truth["purity"] - point.predicted.purity_pct))
            bioactive_errors.append(abs(truth["bioactive"] - point.predicted.bioactive_mg_per_g))
            meets = "OK " if truth["purity"] >= args.min_purity else "MISS"
            print(
                f"    {point.point_id} {point.condition.method.value:20s} "
                f"T={point.condition.temperature_c:5.1f} t={point.condition.time_min:5.0f} "
                f"EtOH={point.condition.ethanol_fraction:.2f} | "
                f"purity pred {point.predicted.purity_pct:5.1f} vs "
                f"true {truth['purity']:5.1f} [{meets}] | bioactive pred "
                f"{point.predicted.bioactive_mg_per_g:5.2f} vs true {truth['bioactive']:5.2f}"
            )

        best_true_purity = max(t["purity"] for t in truths)
        meeting = [t for t in truths if t["purity"] >= args.min_purity]
        best_true_bioactive_at_criterion = (
            max(t["bioactive"] for t in meeting) if meeting else None
        )

        print(
            f"  mean |purity error| {stats.mean(purity_errors):5.2f} pp, "
            f"mean |bioactive error| {stats.mean(bioactive_errors):5.2f} mg/g"
        )
        print(
            f"  best proposed purity {best_true_purity:5.1f}% vs best observed "
            f"{observed_best_purity:5.1f}%  ->  "
            f"{'IMPROVED' if best_true_purity > observed_best_purity else 'NO GAIN'}"
        )

        # What counts as the loop earning its claim. This is a MULTI-objective
        # problem, so "higher purity than the best observed run" is the wrong
        # single test: purity is a specification to satisfy, and the value of the
        # loop is how much bioactive it delivers while satisfying it.
        #
        # A family passes if ANY of these holds:
        #   1. proposals meet the criterion where no observed run did;
        #   2. proposals meet the criterion with more bioactive than the best
        #      observed run that also meets it;
        #   3. the criterion is genuinely unreachable in this design space AND
        #      the optimiser said so instead of quietly answering a different
        #      question.
        reported_infeasible = any(
            "NO condition reaches" in note for note in result.meta.notes
        )

        if meeting and baseline_bioactive is None:
            print(
                f"  PASS: {len(meeting)}/{len(truths)} proposals clear the criterion, which NO "
                f"observed run did (bioactive at criterion: "
                f"{best_true_bioactive_at_criterion:.2f} mg/g)"
            )
        elif meeting and best_true_bioactive_at_criterion > baseline_bioactive:
            delta = best_true_bioactive_at_criterion - baseline_bioactive
            print(
                f"  PASS: {len(meeting)}/{len(truths)} proposals clear the criterion with more "
                f"bioactive than the best qualifying observed run "
                f"({best_true_bioactive_at_criterion:.2f} vs {baseline_bioactive:.2f} mg/g, "
                f"{delta:+.2f})"
            )
        elif meeting:
            failures.append(
                f"{family_name}: proposals meet the criterion but deliver no more bioactive "
                f"than the observed design ({best_true_bioactive_at_criterion:.2f} vs "
                f"{baseline_bioactive:.2f} mg/g)"
            )
            print("  FAIL: criterion met, but no gain over the observed design")
        elif reported_infeasible:
            print(
                f"  PASS (honest refusal): criterion unreachable in this space "
                f"(best proposed {best_true_purity:5.1f}%), and the optimiser reported it "
                "rather than answering a different question"
            )
        else:
            failures.append(
                f"{family_name}: no proposal reaches {args.min_purity:.0f}% purity in ground "
                f"truth (best {best_true_purity:.1f}%) and the optimiser did not report the "
                "criterion as unreachable"
            )
            print(f"  FAIL: criterion missed silently (best {best_true_purity:5.1f}%)")

        # Extrapolation error is not a pass/fail gate, but a surrogate that is
        # 10+ percentage points out at its own proposals is not fit to advise a
        # wet lab, so it gets flagged.
        if stats.mean(purity_errors) > 10.0:
            failures.append(
                f"{family_name}: surrogate purity error at its own proposals is "
                f"{stats.mean(purity_errors):.1f} pp - too large to act on"
            )

    print("\n" + "=" * 72)
    if failures:
        print("VALIDATION FAILED - Tab 4 must not claim closed-loop improvement:")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print("VALIDATION PASSED - proposals beat the observed design on ground truth.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
