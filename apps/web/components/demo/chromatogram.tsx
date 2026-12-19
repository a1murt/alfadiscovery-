"use client";

/**
 * Tab 1's chromatogram: a stem plot of the detected peaks.
 *
 * WHY STEMS AND NOT A TRACE
 * A real LC-MS chromatogram is a continuous signal, and drawing one here would
 * look far better. We do not have one: the dossier is a peak list - retention
 * time, m/z, intensity, nine rows. A smooth curve through nine points would
 * invent every value between them, which is a picture of data we never measured.
 * Stems show exactly what is known and nothing else.
 *
 * WHY THREE COLOURS FOR FOUR VERDICTS
 * `known_rediscovery` deliberately has no series colour. It is the baseline case
 * - the six-out-of-nine that the filter exists to remove - so it takes recessive
 * grey and falls back. The three verdicts worth attention take the three
 * validated categorical slots, in attention order. See globals.css.
 *
 * Hand-built SVG rather than a charting library: the mark specs this follows
 * (4px rounded data-ends, a 2px surface ring where marks overlap, hit targets
 * wider than the painted mark) are not expressible through a plotting library's
 * options, and the whole plot is nine to thirty-one marks.
 */

import { useId, useMemo, useState } from "react";
import { useI18n, type Dict } from "@/lib/demo-i18n";
import type { PeakVerdict, SpectralPeak } from "@/lib/demo-schemas";
import { niceTicks, tickDigits } from "@/lib/viz-scale";
import { cn } from "@/lib/utils";

export const VERDICT_COLOR: Record<PeakVerdict, string> = {
  novel_druglike: "var(--viz-series-1)",
  ambiguous: "var(--viz-series-2)",
  novel_non_druglike: "var(--viz-series-3)",
  known_rediscovery: "var(--viz-neutral)",
};

export const VERDICT_LABEL_KEY: Record<PeakVerdict, keyof Dict> = {
  known_rediscovery: "verdict_known_rediscovery",
  novel_druglike: "verdict_novel_druglike",
  novel_non_druglike: "verdict_novel_non_druglike",
  ambiguous: "verdict_ambiguous",
};

/** Legend order is attention order, so the eye meets the find first. */
const LEGEND_ORDER: PeakVerdict[] = [
  "novel_druglike",
  "ambiguous",
  "novel_non_druglike",
  "known_rediscovery",
];

const W = 760;
const H = 260;
const PAD = { top: 16, right: 16, bottom: 36, left: 48 };
const STEM_WIDTH = 6;
const CAP_RADIUS = 3;
/** Pointer tolerance: a 6px stem is impossible to hit; the hit band is 24px. */
const HIT_WIDTH = 24;

interface Hover {
  peak: SpectralPeak;
  x: number;
  y: number;
}

export function Chromatogram({
  peaks,
  selectedPeakId,
  onSelectPeak,
  className,
}: {
  peaks: SpectralPeak[];
  selectedPeakId?: string | null;
  onSelectPeak?: (peak: SpectralPeak) => void;
  className?: string;
}) {
  const { t } = useI18n();
  const titleId = useId();
  const [hover, setHover] = useState<Hover | null>(null);

  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;

  const { rtMin, rtMax, yMax, placed } = useMemo(() => {
    if (peaks.length === 0) {
      return { rtMin: 0, rtMax: 1, yMax: 1, placed: [] };
    }
    const rts = peaks.map((p) => p.retention_time_min);
    // Pad the x range by 5% so the first and last stems are not flush with the
    // axis - a stem on the frame reads as clipped rather than as data.
    const lo = Math.min(...rts);
    const hi = Math.max(...rts);
    const span = hi - lo || 1;
    const rtMin = lo - span * 0.05;
    const rtMax = hi + span * 0.05;
    const yMax = Math.max(...peaks.map((p) => p.intensity)) || 1;

    const placed = peaks.map((peak) => ({
      peak,
      x: PAD.left + ((peak.retention_time_min - rtMin) / (rtMax - rtMin)) * plotW,
      y: PAD.top + plotH - (peak.intensity / yMax) * plotH,
    }));
    return { rtMin, rtMax, yMax, placed };
  }, [peaks, plotW, plotH]);

  const baseline = PAD.top + plotH;
  const yTicks = [0, 25, 50, 75, 100];
  // Retention time gets round ticks (8, 9, 10...) rather than six equal slices
  // of the range (3.7, 5.6, 7.5...), which no reader can interpolate against.
  const xTicks = niceTicks(rtMin, rtMax, 6);
  const xDigits = tickDigits(xTicks);

  if (peaks.length === 0) {
    return (
      <div className={cn("rounded-md border bg-muted/20 p-8 text-center text-sm text-muted-foreground", className)}>
        —
      </div>
    );
  }

  return (
    <figure className={cn("space-y-2", className)}>
      <figcaption className="text-sm font-medium" id={titleId}>
        {t("chromatogram")}
      </figcaption>

      <div className="relative">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          aria-labelledby={titleId}
          className="w-full"
          onPointerLeave={() => setHover(null)}
        >
          {/* Gridlines: hairline, solid, one step off the surface. */}
          {yTicks.map((pct) => {
            const y = PAD.top + plotH - (pct / 100) * plotH;
            return (
              <line
                key={pct}
                x1={PAD.left}
                x2={W - PAD.right}
                y1={y}
                y2={y}
                stroke="var(--viz-grid)"
                strokeWidth={1}
              />
            );
          })}

          {/* Y axis ticks: intensity is normalised to 100 by the fixture. */}
          {yTicks.map((pct) => {
            const y = PAD.top + plotH - (pct / 100) * plotH;
            return (
              <text
                key={pct}
                x={PAD.left - 8}
                y={y + 4}
                textAnchor="end"
                fontSize={11}
                fill="var(--viz-ink-muted)"
                style={{ fontVariantNumeric: "tabular-nums" }}
              >
                {Math.round((pct / 100) * yMax)}
              </text>
            );
          })}

          {/* X axis ticks in retention-time minutes. */}
          {xTicks.map((rt) => (
            <text
              key={rt}
              x={PAD.left + ((rt - rtMin) / (rtMax - rtMin)) * plotW}
              y={baseline + 18}
              textAnchor="middle"
              fontSize={11}
              fill="var(--viz-ink-muted)"
              style={{ fontVariantNumeric: "tabular-nums" }}
            >
              {rt.toFixed(xDigits)}
            </text>
          ))}

          <line
            x1={PAD.left}
            x2={W - PAD.right}
            y1={baseline}
            y2={baseline}
            stroke="var(--viz-axis)"
            strokeWidth={1}
          />

          {/* Stems, drawn known-first so a coloured find is never hidden behind grey. */}
          {[...placed]
            .sort((a, b) =>
              a.peak.verdict === "known_rediscovery" ? -1 : b.peak.verdict === "known_rediscovery" ? 1 : 0,
            )
            .map(({ peak, x, y }) => {
              const isSelected = peak.peak_id === selectedPeakId;
              const isHovered = hover?.peak.peak_id === peak.peak_id;
              return (
                <g key={peak.peak_id}>
                  <rect
                    x={x - STEM_WIDTH / 2}
                    y={y}
                    width={STEM_WIDTH}
                    height={Math.max(baseline - y, CAP_RADIUS)}
                    rx={CAP_RADIUS}
                    fill={VERDICT_COLOR[peak.verdict]}
                    opacity={isHovered || isSelected ? 1 : 0.9}
                  />
                  {/* Square the stem back onto the baseline: the rounding belongs
                      to the data end only, never to the foot. */}
                  <rect
                    x={x - STEM_WIDTH / 2}
                    y={baseline - CAP_RADIUS}
                    width={STEM_WIDTH}
                    height={CAP_RADIUS}
                    fill={VERDICT_COLOR[peak.verdict]}
                    opacity={isHovered || isSelected ? 1 : 0.9}
                  />
                  {/* Cap dot with a 2px surface ring, so overlapping stems stay legible. */}
                  <circle
                    cx={x}
                    cy={y}
                    r={isSelected ? 6 : 4.5}
                    fill={VERDICT_COLOR[peak.verdict]}
                    stroke="var(--viz-surface)"
                    strokeWidth={2}
                  />
                </g>
              );
            })}

          {/* Hit layer: transparent 24px bands, above every mark. */}
          {placed.map(({ peak, x, y }) => (
            <rect
              key={`hit-${peak.peak_id}`}
              x={x - HIT_WIDTH / 2}
              y={PAD.top}
              width={HIT_WIDTH}
              height={plotH}
              fill="transparent"
              tabIndex={0}
              role="button"
              aria-label={`${peak.peak_id}, m/z ${peak.mz}, ${t(VERDICT_LABEL_KEY[peak.verdict])}`}
              style={{ cursor: onSelectPeak ? "pointer" : "default", outline: "none" }}
              onPointerMove={() => setHover({ peak, x, y })}
              onFocus={() => setHover({ peak, x, y })}
              onBlur={() => setHover(null)}
              onClick={() => onSelectPeak?.(peak)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelectPeak?.(peak);
                }
              }}
            />
          ))}
        </svg>

        {hover && (
          <div
            className="pointer-events-none absolute z-10 min-w-44 rounded-md border bg-popover px-2.5 py-2 text-xs shadow-md"
            style={{
              left: `${(hover.x / W) * 100}%`,
              top: `${(hover.y / H) * 100}%`,
              transform: `translate(${hover.x > W * 0.7 ? "-105%" : "8px"}, -50%)`,
            }}
          >
            {/* Values lead, labels follow: the reader already has the peak. */}
            <div className="flex items-baseline gap-1.5">
              <span
                aria-hidden
                className="inline-block h-0.5 w-3 rounded-full"
                style={{ background: VERDICT_COLOR[hover.peak.verdict] }}
              />
              <span className="font-semibold tabular-nums">{hover.peak.mz.toFixed(4)}</span>
              <span className="text-muted-foreground">{hover.peak.adduct}</span>
            </div>
            <dl className="mt-1 space-y-0.5 text-muted-foreground">
              <div className="flex justify-between gap-3">
                <dt>{t("peakId")}</dt>
                <dd className="font-medium text-foreground">{hover.peak.peak_id}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt>{t("retentionTime")}</dt>
                <dd className="tabular-nums text-foreground">
                  {hover.peak.retention_time_min.toFixed(2)}
                </dd>
              </div>
              {hover.peak.putative_formula && (
                <div className="flex justify-between gap-3">
                  <dt>{t("formula")}</dt>
                  <dd className="text-foreground">{hover.peak.putative_formula}</dd>
                </div>
              )}
              <div className="flex justify-between gap-3">
                <dt>{t("verdict")}</dt>
                <dd className="text-foreground">{t(VERDICT_LABEL_KEY[hover.peak.verdict])}</dd>
              </div>
              {hover.peak.dereplication && (
                <div className="flex justify-between gap-3">
                  <dt>{t("knownAs")}</dt>
                  <dd className="text-foreground">{hover.peak.dereplication.name}</dd>
                </div>
              )}
            </dl>
          </div>
        )}
      </div>

      {/* Legend: the dependable identity channel. Colour never carries it alone. */}
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {LEGEND_ORDER.filter((verdict) => peaks.some((p) => p.verdict === verdict)).map(
          (verdict) => (
            <li key={verdict} className="inline-flex items-center gap-1.5">
              <span
                aria-hidden
                className="inline-block h-2.5 w-2.5 rounded-sm"
                style={{ background: VERDICT_COLOR[verdict] }}
              />
              {t(VERDICT_LABEL_KEY[verdict])}
            </li>
          ),
        )}
      </ul>
    </figure>
  );
}
