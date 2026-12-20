"use client";

/**
 * Tab 3 - 3D co-folding. Boltz-2 puts the ligand into the target and scores it.
 *
 * CACHE FIRST, LIVE ON REQUEST
 * Ten flagship pairs are pre-computed, so the headline moments are instant. The
 * "re-run live inference" button exists to prove the cloud path is real, and it
 * says what it costs before it is pressed - tens of seconds, and a slice of the
 * project's free quota.
 *
 * THE EMPTY STATE IS A FEATURE
 * When a pair has no cached complex and no provider is configured, this screen
 * shows nothing in the viewer and says why. It would be trivial to render a
 * plausible-looking structure instead, and that is precisely the thing a
 * discovery platform must never do: a fabricated pose is indistinguishable from
 * a real one on screen, and the people watching cannot check it.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { CircleSlash, Info, Zap } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { MolstarViewer } from "@/components/molstar-viewer-loader";
import { useDemoState } from "./demo-state";
import { HonestyWarning, ProvenanceStrip } from "./provenance";
import { demoApi } from "@/lib/demo-api";
import { useI18n } from "@/lib/demo-i18n";
import type { CoFoldingResponse, TargetSummary } from "@/lib/demo-schemas";
import { cn } from "@/lib/utils";

/** Below this, an interface score should not be read as a real binding pose. */
const IPTM_CREDIBLE = 0.5;

export function TabCoFolding() {
  const { t } = useI18n();
  const { candidate, targetId, setTargetId } = useDemoState();

  const targetsQuery = useQuery({
    queryKey: ["demo", "targets"],
    queryFn: demoApi.listTargets,
    staleTime: Infinity,
  });

  useEffect(() => {
    if (!targetId && targetsQuery.data) {
      setTargetId(targetsQuery.data.targets[0]?.target_id ?? null);
    }
  }, [targetId, targetsQuery.data, setTargetId]);

  const fold = useMutation({
    mutationFn: (input: { forceLive: boolean }) =>
      demoApi.coFold({
        target_id: targetId as string,
        smiles: candidate?.smiles as string,
        force_live: input.forceLive,
      }),
  });

  const target = targetsQuery.data?.targets.find((entry) => entry.target_id === targetId);
  const ready = Boolean(targetId && candidate?.smiles);

  return (
    <div className="space-y-5">
      {!candidate && (
        <HonestyWarning
          title={t("structureInput")}
          body={t("tab2Hint")}
        />
      )}

      <section>
        <h2 className="mb-2 text-sm font-medium text-muted-foreground">{t("selectTarget")}</h2>
        {targetsQuery.isLoading ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {[0, 1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-24" />
            ))}
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {targetsQuery.data?.targets.map((entry) => (
              <TargetCard
                key={entry.target_id}
                target={entry}
                selected={entry.target_id === targetId}
                onSelect={() => setTargetId(entry.target_id)}
              />
            ))}
          </div>
        )}
      </section>

      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={!ready || fold.isPending} onClick={() => fold.mutate({ forceLive: false })}>
          {fold.isPending ? t("loading") : t("runCoFolding")}
        </Button>
        <Button
          variant="outline"
          disabled={!ready || fold.isPending}
          onClick={() => fold.mutate({ forceLive: true })}
        >
          <Zap className="mr-1 h-4 w-4" aria-hidden />
          {t("rerunLive")}
        </Button>
        <p className="text-xs text-muted-foreground">{t("rerunLiveHint")}</p>
      </div>

      {candidate && (
        <p className="font-mono text-xs text-muted-foreground">
          {candidate.label}: {candidate.smiles}
        </p>
      )}

      {candidate?.isProposed && (
        <HonestyWarning
          title={t("proposedStructure")}
          body={t("proposedStructureWarning")}
        />
      )}

      {fold.isPending && <Skeleton className="h-[420px]" />}

      {fold.isError && (
        <HonestyWarning
          tone="critical"
          title={t("errorTitle")}
          body={(fold.error as Error).message}
        />
      )}

      {fold.data && <FoldResult result={fold.data} target={target} />}
    </div>
  );
}

function TargetCard({
  target,
  selected,
  onSelect,
}: {
  target: TargetSummary;
  selected: boolean;
  onSelect: () => void;
}) {
  const { t } = useI18n();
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
      <p className="font-semibold">{target.gene_name}</p>
      <p className="text-xs text-muted-foreground">{target.domain_label}</p>
      <p className="mt-1 text-xs tabular-nums text-muted-foreground">
        {target.residue_span[0]}–{target.residue_span[1]} ({target.sequence_length} aa)
      </p>
      {!target.sequence_available && (
        <Badge variant="warning" className="mt-1.5 font-normal">
          {t("sequenceMissing")}
        </Badge>
      )}
      {target.binding_site_residues.length === 0 && (
        <p className="mt-1 text-xs text-muted-foreground">{t("bindingSiteUnverified")}</p>
      )}
    </button>
  );
}

function FoldResult({
  result,
  target,
}: {
  result: CoFoldingResponse;
  target?: TargetSummary;
}) {
  const { t } = useI18n();
  const [viewerKey] = useState(() => Math.random().toString(36).slice(2));
  const hasComplex = Boolean(result.mmcif_url);
  const iptm = result.confidence.iptm;

  return (
    <div className="space-y-5">
      {!result.guardrails.passed && (
        <HonestyWarning
          tone="critical"
          title={t("guardrailRefused")}
          body={`${t("heavyAtoms")} ${result.guardrails.heavy_atoms} / ${result.guardrails.heavy_atom_limit}, ${t("targetResidues")} ${result.guardrails.target_residues} / ${result.guardrails.target_residue_limit}`}
        />
      )}

      <div className="grid gap-5 lg:grid-cols-[3fr_2fr]">
        <Card className="overflow-hidden">
          <CardContent className="p-0">
            {hasComplex ? (
              <MolstarViewer
                key={viewerKey}
                complexUrl={demoApi.structureUrl(result.mmcif_url as string)}
                complexFormat="mmcif"
                className="h-[420px] w-full"
              />
            ) : (
              <div className="flex h-[420px] flex-col items-center justify-center gap-3 bg-muted/20 p-8 text-center">
                <CircleSlash className="h-8 w-8 text-muted-foreground" aria-hidden />
                <p className="font-medium">{t("noComplex")}</p>
                <p className="max-w-md text-sm text-muted-foreground">{t("noComplexHint")}</p>
              </div>
            )}
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                {result.gene_name}
                <span className="ml-2 text-sm font-normal text-muted-foreground">
                  {result.provider}
                </span>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              <MetricRow
                label={t("bindingProbability")}
                value={
                  result.binding_probability_pct === null
                    ? null
                    : `${result.binding_probability_pct.toFixed(1)}%`
                }
              />
              <MetricRow
                label={t("predictedIc50")}
                value={
                  result.predicted_ic50_um === null
                    ? null
                    : `${result.predicted_ic50_um.toFixed(3)} µM`
                }
              />
              <MetricRow
                label={t("interfaceConfidence")}
                value={iptm === null ? null : iptm.toFixed(3)}
                emphasis={iptm !== null && iptm < IPTM_CREDIBLE}
              />
              <MetricRow
                label={t("structureConfidence")}
                value={result.confidence.ptm === null ? null : result.confidence.ptm.toFixed(3)}
              />
            </CardContent>
          </Card>

          {iptm !== null && iptm < IPTM_CREDIBLE && (
            <HonestyWarning
              title={t("interfaceConfidence")}
              body={t("lowConfidenceWarning")}
            />
          )}

          <Card>
            <CardHeader>
              <CardTitle className="text-base">{t("guardrails")}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              <MetricRow
                label={t("heavyAtoms")}
                value={`${result.guardrails.heavy_atoms} / ${result.guardrails.heavy_atom_limit}`}
              />
              <MetricRow
                label={t("targetResidues")}
                value={`${result.guardrails.target_residues} / ${result.guardrails.target_residue_limit}`}
              />
            </CardContent>
          </Card>

          {target && target.binding_site_residues.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">{t("bindingSite")}</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                <div className="flex flex-wrap gap-1.5">
                  {target.binding_site_residues.map((residue) => (
                    <code key={residue} className="rounded bg-muted px-1.5 py-0.5 text-xs">
                      {residue}
                    </code>
                  ))}
                </div>
                {target.binding_site_source === "literature_annotation_pending_verification" && (
                  <p className="flex gap-1.5 text-xs text-muted-foreground">
                    <Info className="mt-0.5 h-3 w-3 shrink-0" aria-hidden />
                    {t("bindingSiteUnverified")}
                  </p>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      <ProvenanceStrip meta={result.meta} />
    </div>
  );
}

function MetricRow({
  label,
  value,
  emphasis,
}: {
  label: string;
  value: string | null;
  emphasis?: boolean;
}) {
  const { t } = useI18n();
  return (
    <div className="flex items-baseline justify-between gap-4">
      <span className="text-muted-foreground">{label}</span>
      {value === null ? (
        // Never a zero: a blank says "not computed", a 0 would say "no binding".
        <span className="text-xs text-muted-foreground">{t("notComputed")}</span>
      ) : (
        <span
          className={cn("tabular-nums font-medium", emphasis && "font-semibold")}
          style={emphasis ? { color: "var(--viz-status-warning)" } : undefined}
        >
          {value}
        </span>
      )}
    </div>
  );
}
