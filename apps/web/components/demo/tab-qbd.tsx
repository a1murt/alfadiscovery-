"use client";

/**
 * Tab 4 - the Task-5 QbD optimiser. Which extraction runs to do next.
 *
 * THE REFUSAL HAS TO BE AS VISIBLE AS A SUCCESS
 * The purity criterion is a hard specification, so for some families no
 * condition in the design space can reach it. The optimiser then returns the
 * best achievable purity and says the criterion is unreachable. That is the
 * correct scientific answer and the easiest one to accidentally hide: drop the
 * note, and five proposals at 78% under an 80% criterion look like five
 * successes. This screen therefore reads the criterion off the response, draws
 * it as a reference line, and prints an explicit banner when no proposal clears
 * it.
 *
 * THE THERMAL CEILING IS NOT A SLIDER DEFAULT
 * It comes from the family's own matrix (70 C for Euphorbiaceae's ingenane
 * diterpenes, 85 C for Apiaceae). The UI shows it as a read-only fact, because
 * it is a property of the molecule, not a preference of the operator.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { AlertOctagon, Download, Thermometer } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Slider } from "@/components/ui/slider";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { METHOD_LABEL_KEY, ParetoPlot } from "./pareto-plot";
import { useDemoState } from "./demo-state";
import { HonestyWarning, ProvenanceStrip } from "./provenance";
import { demoApi } from "@/lib/demo-api";
import { useI18n } from "@/lib/demo-i18n";
import {
  botanicalFamilySchema,
  type BotanicalFamily,
  type QbDResponse,
} from "@/lib/demo-schemas";
import { cn } from "@/lib/utils";

const FAMILIES = botanicalFamilySchema.options as readonly BotanicalFamily[];

export function TabQbD() {
  const { t } = useI18n();
  const { family, setFamily } = useDemoState();
  const [minPurity, setMinPurity] = useState(80);
  const [weights, setWeights] = useState({ purity: 1, yield: 1, bioactivity: 1 });

  const optimize = useMutation({
    mutationFn: () =>
      demoApi.optimizeQbD({
        plant_family: family,
        min_purity_pct: minPurity,
        weight_purity: weights.purity,
        weight_yield: weights.yield,
        weight_bioactivity: weights.bioactivity,
      }),
  });

  return (
    <div className="space-y-5">
      {/* Controls in one row above the content they scope. */}
      <Card>
        <CardContent className="grid gap-5 pt-6 lg:grid-cols-[1fr_1fr_2fr]">
          <div className="space-y-2">
            <Label>{t("selectFamily")}</Label>
            <div className="flex flex-wrap gap-1.5">
              {FAMILIES.map((entry) => (
                <button
                  key={entry}
                  type="button"
                  aria-pressed={entry === family}
                  onClick={() => setFamily(entry)}
                  className={cn(
                    "rounded-md border px-2.5 py-1 text-sm transition-colors",
                    entry === family ? "border-primary bg-accent" : "hover:bg-accent/50",
                  )}
                >
                  {entry}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-2">
            <Label htmlFor="min-purity">
              {t("purityCriterion")}{" "}
              <span className="tabular-nums font-semibold">{minPurity}%</span>
            </Label>
            <Slider
              id="min-purity"
              min={50}
              max={95}
              step={1}
              value={[minPurity]}
              onValueChange={([value]) => setMinPurity(value ?? 80)}
            />
          </div>

          <div className="space-y-2">
            <Label>{t("priorities")}</Label>
            <div className="grid gap-2 sm:grid-cols-3">
              <WeightSlider
                label={t("weightPurity")}
                value={weights.purity}
                onChange={(value) => setWeights((w) => ({ ...w, purity: value }))}
              />
              <WeightSlider
                label={t("weightYield")}
                value={weights.yield}
                onChange={(value) => setWeights((w) => ({ ...w, yield: value }))}
              />
              <WeightSlider
                label={t("weightBioactivity")}
                value={weights.bioactivity}
                onChange={(value) => setWeights((w) => ({ ...w, bioactivity: value }))}
              />
            </div>
          </div>
        </CardContent>
      </Card>

      <Button onClick={() => optimize.mutate()} disabled={optimize.isPending}>
        {optimize.isPending ? t("loading") : t("optimize")}
      </Button>

      {optimize.isPending && <Skeleton className="h-96" />}

      {optimize.isError && (
        <HonestyWarning
          tone="critical"
          title={t("errorTitle")}
          body={(optimize.error as Error).message}
        />
      )}

      {optimize.data && <QbDResult result={optimize.data} />}
    </div>
  );
}

function WeightSlider({
  label,
  value,
  onChange,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
}) {
  return (
    <div className="space-y-1">
      <p className="text-xs text-muted-foreground">
        {label} <span className="tabular-nums">{value.toFixed(1)}</span>
      </p>
      <Slider
        min={0}
        max={1}
        step={0.1}
        value={[value]}
        onValueChange={([next]) => onChange(next ?? 0)}
        aria-label={label}
      />
    </div>
  );
}

function QbDResult({ result }: { result: QbDResponse }) {
  const { t } = useI18n();
  const spec = result.design_space.purity_specification_pct;

  // The optimiser's own refusal, read off the data rather than off a flag: if no
  // proposal clears the specification, the criterion was not met, whatever the
  // ranking looks like.
  const bestProposed = result.next_experiments.reduce(
    (best, point) => Math.max(best, point.predicted.purity_pct),
    0,
  );
  const criterionUnreachable =
    result.next_experiments.length > 0 && bestProposed < spec;

  return (
    <div className="space-y-5">
      {criterionUnreachable && (
        <HonestyWarning
          title={t("criterionUnreachable")}
          body={`${t("purityCriterion")} ${spec.toFixed(0)}% — ${bestProposed.toFixed(1)}%. ${result.design_space.constraint_note}`}
        />
      )}

      <section className="grid gap-3 sm:grid-cols-4">
        <Fact label={t("observedRuns")} value={String(result.observed_runs)} />
        <Fact
          label={t("thermalCeiling")}
          value={`${result.design_space.thermal_ceiling_c.toFixed(0)} °C`}
          icon={<Thermometer className="h-3.5 w-3.5" aria-hidden />}
        />
        <Fact label={t("purityCriterion")} value={`${spec.toFixed(0)}%`} />
        <Fact
          label={t("paretoFront")}
          value={String(result.points.filter((p) => p.on_pareto_front).length)}
        />
      </section>

      <Card>
        <CardContent className="pt-6">
          <ParetoPlot
            observed={result.points}
            proposed={result.next_experiments}
            puritySpecification={spec}
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-base">
            {t("proposedRuns")}
            {/* A real link, not a button that calls fetch: the browser owns
                the download, so the file lands in the user's downloads folder
                with the filename the API chose, and a slow render never blocks
                it. When the optimiser proposed nothing there is no file to
                offer, and the control says so instead of failing on click. */}
            {result.xlsx_export_path ? (
              <Button size="sm" variant="outline" asChild>
                <a href={demoApi.exportUrl(result.xlsx_export_path)} download>
                  <Download className="mr-1 h-3.5 w-3.5" aria-hidden />
                  {t("exportXlsx")}
                </a>
              </Button>
            ) : (
              <Button size="sm" variant="outline" disabled title={t("exportNotReady")}>
                <Download className="mr-1 h-3.5 w-3.5" aria-hidden />
                {t("exportXlsx")}
              </Button>
            )}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("rank")}</TableHead>
                  <TableHead>{t("method")}</TableHead>
                  <TableHead className="text-right">{t("temperature")}</TableHead>
                  <TableHead className="text-right">{t("time")}</TableHead>
                  <TableHead className="text-right">{t("ethanol")}</TableHead>
                  <TableHead className="text-right">{t("pressure")}</TableHead>
                  <TableHead className="text-right">{t("purity")}</TableHead>
                  <TableHead className="text-right">{t("yield")}</TableHead>
                  <TableHead className="text-right">{t("bioactive")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {result.next_experiments.map((point, index) => {
                  const meetsSpec = point.predicted.purity_pct >= spec;
                  return (
                    <TableRow key={point.point_id}>
                      <TableCell className="tabular-nums">{index + 1}</TableCell>
                      <TableCell className="whitespace-nowrap">
                        {t(METHOD_LABEL_KEY[point.condition.method])}
                        {point.thermal_degradation_risk && (
                          <Badge variant="destructive" className="ml-1.5 font-normal">
                            {t("thermalRisk")}
                          </Badge>
                        )}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {point.condition.temperature_c.toFixed(1)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {point.condition.time_min.toFixed(0)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {point.condition.ethanol_fraction.toFixed(2)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {point.condition.pressure_bar.toFixed(0)}
                      </TableCell>
                      <TableCell
                        className="text-right tabular-nums font-medium"
                        style={
                          meetsSpec
                            ? { color: "var(--viz-status-good)" }
                            : { color: "var(--viz-status-warning)" }
                        }
                      >
                        {point.predicted.purity_pct.toFixed(1)}
                        {point.uncertainty && (
                          <span className="ml-1 text-xs font-normal text-muted-foreground">
                            ±{point.uncertainty.purity_sigma.toFixed(1)}
                          </span>
                        )}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {point.predicted.yield_pct.toFixed(1)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {point.predicted.bioactive_mg_per_g.toFixed(2)}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
          {result.next_experiments.length === 0 && (
            <p className="flex items-center gap-2 py-4 text-sm text-muted-foreground">
              <AlertOctagon className="h-4 w-4" aria-hidden />
              {result.design_space.constraint_note}
            </p>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t("designSpace")}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <RangeRow
              label={t("temperature")}
              range={result.design_space.temperature_c}
              digits={1}
            />
            <RangeRow label={t("time")} range={result.design_space.time_min} digits={0} />
            <RangeRow
              label={t("ethanol")}
              range={result.design_space.ethanol_fraction}
              digits={2}
            />
            {result.design_space.pressure_bar && (
              <RangeRow
                label={t("pressure")}
                range={result.design_space.pressure_bar}
                digits={0}
              />
            )}
            <p className="pt-1 text-xs text-muted-foreground">
              {result.design_space.constraint_note}
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t("drivers")}</CardTitle>
          </CardHeader>
          <CardContent>
            <ShapBars drivers={result.shap_drivers} />
          </CardContent>
        </Card>
      </div>

      <ProvenanceStrip meta={result.meta} />
    </div>
  );
}

/**
 * The SHAP drivers as a thin bar chart per response.
 *
 * One series, so no legend: the card title says what is plotted. Magnitude is a
 * single quantity, so it takes the sequential hue rather than a categorical
 * slot, and the sign rides in the arrow glyph next to the name - never in a
 * second colour, which would read as a second series.
 */
function ShapBars({ drivers }: { drivers: QbDResponse["shap_drivers"] }) {
  const { t } = useI18n();
  const responses = Array.from(new Set(drivers.map((d) => d.response)));

  return (
    <div className="space-y-4">
      {responses.map((response) => {
        const rows = drivers
          .filter((d) => d.response === response)
          .sort((a, b) => b.mean_abs_shap - a.mean_abs_shap)
          .slice(0, 5);
        const max = Math.max(...rows.map((r) => r.mean_abs_shap), 1e-9);

        return (
          <div key={response}>
            <p className="mb-1.5 text-xs font-medium text-muted-foreground">{response}</p>
            <ul className="space-y-1">
              {rows.map((row) => (
                <li key={`${response}-${row.feature}`} className="flex items-center gap-2">
                  <span className="w-32 shrink-0 truncate text-xs" title={row.feature}>
                    {row.feature}
                  </span>
                  <span className="relative h-2 flex-1 overflow-hidden rounded-full bg-muted">
                    <span
                      className="absolute inset-y-0 left-0 rounded-full"
                      style={{
                        width: `${(row.mean_abs_shap / max) * 100}%`,
                        background: "var(--viz-series-1)",
                      }}
                    />
                  </span>
                  <span
                    className="w-6 shrink-0 text-center text-xs text-muted-foreground"
                    title={row.direction}
                    aria-label={row.direction}
                  >
                    {row.direction === "increases" ? "↑" : row.direction === "decreases" ? "↓" : "~"}
                  </span>
                  <span className="w-12 shrink-0 text-right text-xs tabular-nums text-muted-foreground">
                    {row.mean_abs_shap.toFixed(2)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      {responses.length === 0 && (
        <p className="text-sm text-muted-foreground">{t("notComputed")}</p>
      )}
    </div>
  );
}

function Fact({
  label,
  value,
  icon,
}: {
  label: string;
  value: string;
  icon?: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border p-3">
      <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
        {icon}
        {label}
      </p>
      <p className="mt-0.5 text-xl font-semibold tabular-nums">{value}</p>
    </div>
  );
}

function RangeRow({
  label,
  range,
  digits,
}: {
  label: string;
  range: readonly [number, number];
  digits: number;
}) {
  return (
    <div className="flex justify-between gap-4">
      <span className="text-muted-foreground">{label}</span>
      <span className="tabular-nums">
        {range[0].toFixed(digits)} – {range[1].toFixed(digits)}
      </span>
    </div>
  );
}
