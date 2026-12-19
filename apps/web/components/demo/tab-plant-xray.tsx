"use client";

/**
 * Tab 1 - Plant X-Ray. Dereplication: what in this extract is actually new.
 *
 * The headline number is the rediscovery rate, and it is deliberately the first
 * thing on screen. The programme's whole case for an AI filter rests on it: if
 * two thirds of an extract is already in the literature, isolating everything is
 * three months spent rediscovering apigenin.
 */

import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, FlaskConical } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Chromatogram, VERDICT_COLOR, VERDICT_LABEL_KEY } from "./chromatogram";
import { useDemoState } from "./demo-state";
import { HonestyWarning, ProvenanceStrip } from "./provenance";
import { demoApi } from "@/lib/demo-api";
import { useI18n } from "@/lib/demo-i18n";
import type { PlantSummary, SpectralPeak } from "@/lib/demo-schemas";
import { cn } from "@/lib/utils";

export function TabPlantXRay() {
  const { t, locale } = useI18n();
  const { plantId, setPlantId, sendToSafety } = useDemoState();
  const [selectedPeakId, setSelectedPeakId] = useState<string | null>(null);

  const plantsQuery = useQuery({
    queryKey: ["demo", "plants"],
    queryFn: demoApi.listPlants,
    staleTime: Infinity,
  });

  // Open on the golden-hit dossier: it is the storyline the demo is built around,
  // and an empty first screen wastes the operator's opening sentence.
  useEffect(() => {
    if (!plantId && plantsQuery.data) {
      const golden = plantsQuery.data.plants.find((p) => p.storyline === "golden_hit");
      setPlantId(golden?.plant_id ?? plantsQuery.data.plants[0]?.plant_id ?? null);
    }
  }, [plantId, plantsQuery.data, setPlantId]);

  const analysisQuery = useQuery({
    queryKey: ["demo", "metabolomics", plantId],
    queryFn: () => demoApi.analyzePlant({ plant_id: plantId as string }),
    enabled: Boolean(plantId),
  });

  const summary = plantsQuery.data?.plants.find((p) => p.plant_id === plantId);
  const peaks = analysisQuery.data?.peaks ?? [];
  const selectedPeak = peaks.find((p) => p.peak_id === selectedPeakId) ?? null;

  return (
    <div className="space-y-5">
      <section>
        <h2 className="mb-2 text-sm font-medium text-muted-foreground">{t("selectPlant")}</h2>
        {plantsQuery.isLoading ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-28" />
            ))}
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {plantsQuery.data?.plants.map((plant) => (
              <PlantCard
                key={plant.plant_id}
                plant={plant}
                selected={plant.plant_id === plantId}
                onSelect={() => {
                  setPlantId(plant.plant_id);
                  setSelectedPeakId(null);
                }}
              />
            ))}
          </div>
        )}
      </section>

      {analysisQuery.isLoading && <Skeleton className="h-72" />}

      {analysisQuery.isError && (
        <HonestyWarning
          tone="critical"
          title={t("errorTitle")}
          body={(analysisQuery.error as Error).message}
        />
      )}

      {analysisQuery.data && (
        <>
          <section className="grid gap-3 sm:grid-cols-3">
            <StatTile
              label={t("rediscoveryRate")}
              value={`${Math.round(analysisQuery.data.counts.rediscovery_rate * 100)}%`}
              detail={`${analysisQuery.data.counts.known_rediscovery} / ${analysisQuery.data.counts.total}`}
            />
            <StatTile
              label={t("novelPeaks")}
              value={String(
                analysisQuery.data.counts.novel_druglike +
                  analysisQuery.data.counts.novel_non_druglike +
                  analysisQuery.data.counts.ambiguous,
              )}
              detail={`${analysisQuery.data.counts.novel_druglike} ${t("verdict_novel_druglike").toLowerCase()}`}
              accent
            />
            <StatTile
              label={t("massTolerance")}
              value={`${analysisQuery.data.mass_tolerance_ppm} ppm`}
              detail={analysisQuery.data.reference_library}
            />
          </section>

          <Card>
            <CardContent className="pt-6">
              <Chromatogram
                peaks={peaks}
                selectedPeakId={selectedPeakId}
                onSelectPeak={(peak) => setSelectedPeakId(peak.peak_id)}
              />
            </CardContent>
          </Card>

          {selectedPeak?.structure_is_proposed && (
            <HonestyWarning
              title={t("proposedStructure")}
              body={t("proposedStructureWarning")}
            />
          )}

          <Card>
            <CardHeader>
              <CardTitle className="text-base">{t("peakTable")}</CardTitle>
            </CardHeader>
            <CardContent>
              {/* The table is the relief for the two light-surface series colours
                  that sit below 3:1 contrast: every value in the plot is also
                  readable here, without hovering and without colour vision. */}
              <PeakTable
                peaks={peaks}
                selectedPeakId={selectedPeakId}
                onSelect={setSelectedPeakId}
                onSendToSafety={(peak) =>
                  sendToSafety({
                    smiles: peak.candidate_smiles as string,
                    label: peak.peak_id,
                    isProposed: peak.structure_is_proposed,
                    originPlantId: plantId ?? undefined,
                    originPeakId: peak.peak_id,
                  })
                }
              />
            </CardContent>
          </Card>

          {summary && (
            <p className="text-sm text-muted-foreground">
              {locale === "ru" ? summary.storyline_headline_ru : summary.storyline_headline_en}
            </p>
          )}

          <ProvenanceStrip meta={analysisQuery.data.meta} />
        </>
      )}
    </div>
  );
}

function PlantCard({
  plant,
  selected,
  onSelect,
}: {
  plant: PlantSummary;
  selected: boolean;
  onSelect: () => void;
}) {
  const { locale } = useI18n();
  const commonName = locale === "ru" ? plant.common_name_ru : plant.common_name_kk;

  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={cn(
        "rounded-lg border p-3 text-left transition-colors",
        selected ? "border-primary bg-accent" : "hover:bg-accent/50",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="font-medium italic">{plant.scientific_name}</span>
        <FlaskConical className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
      </div>
      {commonName && (
        <p className="text-xs text-muted-foreground">{commonName}</p>
      )}
      <p className="mt-1 text-xs text-muted-foreground">{plant.family}</p>
      <div className="mt-2 flex items-center gap-2 text-xs">
        <Badge variant="secondary" className="font-normal">
          {plant.peak_count} peaks
        </Badge>
        {plant.novel_peak_count > 0 && (
          <span
            className="inline-flex items-center gap-1 font-medium"
            style={{ color: "var(--viz-series-1)" }}
          >
            <span
              aria-hidden
              className="inline-block h-2 w-2 rounded-full"
              style={{ background: "var(--viz-series-1)" }}
            />
            {plant.novel_peak_count}
          </span>
        )}
      </div>
    </button>
  );
}

function StatTile({
  label,
  value,
  detail,
  accent,
}: {
  label: string;
  value: string;
  detail?: string;
  accent?: boolean;
}) {
  return (
    <div className="rounded-lg border p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p
        className="mt-0.5 text-2xl font-semibold"
        style={accent ? { color: "var(--viz-series-1)" } : undefined}
      >
        {value}
      </p>
      {detail && <p className="text-xs text-muted-foreground">{detail}</p>}
    </div>
  );
}

function PeakTable({
  peaks,
  selectedPeakId,
  onSelect,
  onSendToSafety,
}: {
  peaks: SpectralPeak[];
  selectedPeakId: string | null;
  onSelect: (peakId: string) => void;
  onSendToSafety: (peak: SpectralPeak) => void;
}) {
  const { t } = useI18n();

  // Intensity order is the order the service returns; keeping it means the table
  // and the operator's eye agree on which peak is the big one.
  const rows = useMemo(() => peaks, [peaks]);

  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t("peakId")}</TableHead>
            <TableHead className="text-right">{t("retentionTime")}</TableHead>
            <TableHead className="text-right">{t("mz")}</TableHead>
            <TableHead className="text-right">{t("intensity")}</TableHead>
            <TableHead>{t("formula")}</TableHead>
            <TableHead>{t("verdict")}</TableHead>
            <TableHead>{t("knownAs")}</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((peak) => (
            <TableRow
              key={peak.peak_id}
              onClick={() => onSelect(peak.peak_id)}
              className={cn(
                "cursor-pointer",
                peak.peak_id === selectedPeakId && "bg-accent",
              )}
            >
              <TableCell className="font-medium">
                <span className="inline-flex items-center gap-2">
                  <span
                    aria-hidden
                    className="inline-block h-2.5 w-2.5 shrink-0 rounded-sm"
                    style={{ background: VERDICT_COLOR[peak.verdict] }}
                  />
                  {peak.peak_id}
                </span>
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {peak.retention_time_min.toFixed(2)}
              </TableCell>
              <TableCell className="text-right tabular-nums">{peak.mz.toFixed(4)}</TableCell>
              <TableCell className="text-right tabular-nums">
                {peak.intensity.toFixed(1)}
              </TableCell>
              <TableCell className="whitespace-nowrap">
                {peak.putative_formula ?? "—"}
              </TableCell>
              <TableCell className="whitespace-nowrap">
                {t(VERDICT_LABEL_KEY[peak.verdict])}
                {peak.structure_is_proposed && (
                  <Badge variant="warning" className="ml-1.5 font-normal">
                    {t("proposedStructure")}
                  </Badge>
                )}
              </TableCell>
              <TableCell className="text-muted-foreground">
                {peak.dereplication ? (
                  <span>
                    {peak.dereplication.name}
                    <span className="ml-1 tabular-nums text-xs">
                      ({peak.dereplication.mass_error_ppm.toFixed(1)} ppm)
                    </span>
                  </span>
                ) : (
                  "—"
                )}
              </TableCell>
              <TableCell className="text-right">
                {peak.candidate_smiles ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={(event) => {
                      event.stopPropagation();
                      onSendToSafety(peak);
                    }}
                  >
                    {t("sendToSafety")}
                    <ArrowRight className="ml-1 h-3.5 w-3.5" aria-hidden />
                  </Button>
                ) : (
                  <span className="text-xs text-muted-foreground">
                    {t("noStructureClaimed")}
                  </span>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
