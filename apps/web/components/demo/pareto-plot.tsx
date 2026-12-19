"use client";

/**
 * Tab 4's trade-off plot: purity against yield, observed runs beside proposals.
 *
 * It exists to make one thing visible in a second: purity and yield pull against
 * each other (the generated matrix has corr ~ -0.58), so "more of both" is not
 * available and the optimiser is choosing a point on a frontier, not finding a
 * free lunch.
 *
 * THE ENCODING, AND WHY IT IS NOT FOUR COLOURS
 *   proposed runs            -> series slot 1, filled dot    (the answer)
 *   observed, on the front   -> series slot 2, filled dot    (the frontier so far)
 *   observed, behind it      -> recessive grey, small dot    (context, not a series)
 *   above the thermal ceiling-> status critical, an x glyph  (a state, not a series)
 * Only two categorical slots are spent. The thermal flag is a status, so it ships
 * as a distinct SHAPE plus a legend entry - never as colour alone - and the
 * status palette is never borrowed for an ordinary series.
 *
 * The purity specification is drawn as a reference line: 1.5px dashed, secondary
 * ink, never a series colour, ending in its name and number. A proposal below it
 * is the optimiser reporting that the criterion is unreachable, and the line is
 * what makes that legible instead of looking like a near miss.
 */

import { useId, useMemo, useState } from "react";
import { X } from "lucide-react";
import { useI18n, type Dict } from "@/lib/demo-i18n";
import { niceTicks, tickDigits } from "@/lib/viz-scale";
import type { ExtractionMethod, QbDPoint } from "@/lib/demo-schemas";
import { cn } from "@/lib/utils";

const W = 760;
const H = 320;
const PAD = { top: 18, right: 16, bottom: 40, left: 52 };
/** A dot is a pinpoint; the pointer only has to be nearest, not dead-centre. */
const NEAREST_RADIUS_PX = 40;

type Kind = "proposed" | "front" | "observed" | "thermal";

const KIND_COLOR: Record<Kind, string> = {
  proposed: "var(--viz-series-1)",
  front: "var(--viz-series-2)",
  observed: "var(--viz-neutral)",
  thermal: "var(--viz-status-critical)",
};

export const METHOD_LABEL_KEY: Record<ExtractionMethod, keyof Dict> = {
  maceration: "method_maceration",
  ultrasound_assisted: "method_ultrasound_assisted",
  microwave_assisted: "method_microwave_assisted",
  supercritical_co2: "method_supercritical_co2",
  soxhlet: "method_soxhlet",
};

function classify(point: QbDPoint): Kind {
  if (!point.is_observed) return "proposed";
  if (point.thermal_degradation_risk) return "thermal";
  if (point.on_pareto_front) return "front";
  return "observed";
}

interface Placed {
  point: QbDPoint;
  kind: Kind;
  x: number;
  y: number;
}

export function ParetoPlot({
  observed,
  proposed,
  puritySpecification,
  className,
}: {
  observed: QbDPoint[];
  proposed: QbDPoint[];
  puritySpecification: number;
  className?: string;
}) {
  const { t } = useI18n();
  const titleId = useId();
  const [hover, setHover] = useState<Placed | null>(null);

  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;

  const { placed, xTicks, yTicks, xDigits, yDigits, scaleY } = useMemo(() => {
    const all = [...observed, ...proposed];
    if (all.length === 0) {
      return {
        placed: [] as Placed[],
        xTicks: [],
        yTicks: [],
        xDigits: 0,
        yDigits: 0,
        scaleY: () => 0,
      };
    }

    const outcome = (p: QbDPoint) => p.measured ?? p.predicted;
    const xs = all.map((p) => outcome(p).yield_pct);
    const ys = all.map((p) => outcome(p).purity_pct);

    // The specification line has to be inside the frame even when no run reaches
    // it - otherwise an unreachable criterion silently falls off the plot and the
    // refusal looks like a success.
    const yLo = Math.min(...ys, puritySpecification) - 3;
    const yHi = Math.max(...ys, puritySpecification) + 3;
    const xLo = Math.max(0, Math.min(...xs) - 1);
    const xHi = Math.max(...xs) + 1;

    const scaleX = (v: number) => PAD.left + ((v - xLo) / (xHi - xLo || 1)) * plotW;
    const scaleY = (v: number) => PAD.top + plotH - ((v - yLo) / (yHi - yLo || 1)) * plotH;

    const placed: Placed[] = all.map((point) => ({
      point,
      kind: classify(point),
      x: scaleX(outcome(point).yield_pct),
      y: scaleY(outcome(point).purity_pct),
    }));

    const rawX = niceTicks(xLo, xHi, 6);
    const rawY = niceTicks(yLo, yHi, 5);

    return {
      placed,
      xTicks: rawX.map((v) => ({ v, x: scaleX(v) })),
      yTicks: rawY.map((v) => ({ v, y: scaleY(v) })),
      xDigits: tickDigits(rawX),
      yDigits: tickDigits(rawY),
      scaleY,
    };
  }, [observed, proposed, puritySpecification, plotW, plotH]);

  if (placed.length === 0) {
    return (
      <div className={cn("rounded-md border bg-muted/20 p-8 text-center text-sm text-muted-foreground", className)}>
        —
      </div>
    );
  }

  const specY = scaleY(puritySpecification);
  const presentKinds = new Set(placed.map((p) => p.kind));

  function onMove(event: React.PointerEvent<SVGSVGElement>) {
    const svg = event.currentTarget;
    const rect = svg.getBoundingClientRect();
    // The viewBox is scaled to the element, so pointer pixels need converting
    // before any distance comparison - otherwise the hit radius is wrong on
    // every display width but one.
    const sx = ((event.clientX - rect.left) / rect.width) * W;
    const sy = ((event.clientY - rect.top) / rect.height) * H;
    const scale = W / rect.width;
    const limit = NEAREST_RADIUS_PX * scale;

    let best: Placed | null = null;
    let bestDist = Infinity;
    for (const candidate of placed) {
      const dist = Math.hypot(candidate.x - sx, candidate.y - sy);
      if (dist < bestDist) {
        bestDist = dist;
        best = candidate;
      }
    }
    setHover(bestDist <= limit ? best : null);
  }

  return (
    <figure className={cn("space-y-2", className)}>
      <figcaption className="text-sm font-medium" id={titleId}>
        {t("purity")} / {t("yield")}
      </figcaption>

      <div className="relative">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          aria-labelledby={titleId}
          className="w-full"
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        >
          {yTicks.map(({ v, y }) => (
            <g key={`y${v}`}>
              <line
                x1={PAD.left}
                x2={W - PAD.right}
                y1={y}
                y2={y}
                stroke="var(--viz-grid)"
                strokeWidth={1}
              />
              <text
                x={PAD.left - 8}
                y={y + 4}
                textAnchor="end"
                fontSize={11}
                fill="var(--viz-ink-muted)"
                style={{ fontVariantNumeric: "tabular-nums" }}
              >
                {v.toFixed(yDigits)}
              </text>
            </g>
          ))}

          {xTicks.map(({ v, x }) => (
            <text
              key={`x${v}`}
              x={x}
              y={H - PAD.bottom + 18}
              textAnchor="middle"
              fontSize={11}
              fill="var(--viz-ink-muted)"
              style={{ fontVariantNumeric: "tabular-nums" }}
            >
              {v.toFixed(xDigits)}
            </text>
          ))}

          <text
            x={PAD.left + plotW / 2}
            y={H - 4}
            textAnchor="middle"
            fontSize={11}
            fill="var(--viz-ink-muted)"
          >
            {t("yield")} (%)
          </text>

          {/* Specification line: dashed, secondary ink, named and numbered.
              The label sits ABOVE the line at its left end, inside the plot, not
              outside the right edge. An outside label has to fit in a fixed
              margin, and "Минимальная чистота 80%" is half again as long as its
              English wording - it was being clipped. Inside the plot the label
              cannot run out of room in any language. */}
          <line
            x1={PAD.left}
            x2={W - PAD.right}
            y1={specY}
            y2={specY}
            stroke="var(--viz-ink-muted)"
            strokeWidth={1.5}
            strokeDasharray="6 4"
          />
          <text
            x={PAD.left + 4}
            y={specY - 6}
            fontSize={11}
            fill="var(--viz-ink-muted)"
          >
            {t("purityCriterion")} {puritySpecification.toFixed(0)}%
          </text>

          {/* Observed context first, then the frontier, then the proposals on top. */}
          {(["observed", "thermal", "front", "proposed"] as Kind[]).flatMap((kind) =>
            placed
              .filter((p) => p.kind === kind)
              .map((p) => {
                const hovered = hover?.point.point_id === p.point.point_id;
                if (kind === "thermal") {
                  // A shape, not a fourth hue: the thermal flag is a state.
                  const r = 4;
                  return (
                    <g key={p.point.point_id} stroke={KIND_COLOR.thermal} strokeWidth={1.8}>
                      <line x1={p.x - r} y1={p.y - r} x2={p.x + r} y2={p.y + r} />
                      <line x1={p.x - r} y1={p.y + r} x2={p.x + r} y2={p.y - r} />
                    </g>
                  );
                }
                return (
                  <circle
                    key={p.point.point_id}
                    cx={p.x}
                    cy={p.y}
                    r={kind === "observed" ? 3.5 : hovered ? 7 : 5.5}
                    fill={KIND_COLOR[kind]}
                    stroke="var(--viz-surface)"
                    strokeWidth={2}
                    opacity={kind === "observed" ? 0.85 : 1}
                  />
                );
              }),
          )}
        </svg>

        {hover && (
          <div
            className="pointer-events-none absolute z-10 min-w-48 rounded-md border bg-popover px-2.5 py-2 text-xs shadow-md"
            style={{
              left: `${(hover.x / W) * 100}%`,
              top: `${(hover.y / H) * 100}%`,
              transform: `translate(${hover.x > W * 0.65 ? "-105%" : "10px"}, -50%)`,
            }}
          >
            <div className="flex items-baseline gap-1.5">
              <span
                aria-hidden
                className="inline-block h-0.5 w-3 rounded-full"
                style={{ background: KIND_COLOR[hover.kind] }}
              />
              <span className="font-semibold">{hover.point.point_id}</span>
              <span className="text-muted-foreground">
                {t(METHOD_LABEL_KEY[hover.point.condition.method])}
              </span>
            </div>
            <dl className="mt-1 space-y-0.5 text-muted-foreground">
              {(
                [
                  [t("purity"), `${(hover.point.measured ?? hover.point.predicted).purity_pct.toFixed(1)}%`],
                  [t("yield"), `${(hover.point.measured ?? hover.point.predicted).yield_pct.toFixed(1)}%`],
                  [
                    t("bioactive"),
                    `${(hover.point.measured ?? hover.point.predicted).bioactive_mg_per_g.toFixed(2)} mg/g`,
                  ],
                  [t("temperature"), hover.point.condition.temperature_c.toFixed(1)],
                  [t("time"), hover.point.condition.time_min.toFixed(0)],
                  [t("ethanol"), hover.point.condition.ethanol_fraction.toFixed(2)],
                ] as const
              ).map(([label, value]) => (
                <div key={label} className="flex justify-between gap-3">
                  <dt>{label}</dt>
                  <dd className="tabular-nums font-medium text-foreground">{value}</dd>
                </div>
              ))}
            </dl>
            {hover.point.thermal_degradation_risk && (
              <p className="mt-1 font-medium" style={{ color: "var(--viz-status-critical)" }}>
                {t("thermalRisk")}
              </p>
            )}
          </div>
        )}
      </div>

      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {presentKinds.has("proposed") && (
          <LegendItem color={KIND_COLOR.proposed} label={t("proposedRuns")} />
        )}
        {presentKinds.has("front") && (
          <LegendItem color={KIND_COLOR.front} label={t("paretoFront")} />
        )}
        {presentKinds.has("observed") && (
          <LegendItem color={KIND_COLOR.observed} label={t("observedRuns")} />
        )}
        {presentKinds.has("thermal") && (
          <li className="inline-flex items-center gap-1.5">
            <X className="h-3 w-3" style={{ color: KIND_COLOR.thermal }} aria-hidden />
            {t("redZone")}
          </li>
        )}
      </ul>
    </figure>
  );
}

function LegendItem({ color, label }: { color: string; label: string }) {
  return (
    <li className="inline-flex items-center gap-1.5">
      <span
        aria-hidden
        className="inline-block h-2.5 w-2.5 rounded-full"
        style={{ background: color }}
      />
      {label}
    </li>
  );
}
