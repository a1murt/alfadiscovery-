"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, FileText } from "lucide-react";

import { api, API_BASE, ApiError } from "@/lib/api";
import type { ResultRow, ScreenStatus } from "@/lib/schemas";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { ProgressStepper } from "@/components/progress-stepper";
import { ResultsTable } from "@/components/results-table";
import { MolstarViewer } from "@/components/molstar-viewer-loader";

const POLL_INTERVAL_MS = 3_000;
const TERMINAL: ScreenStatus[] = ["done", "failed"];

export function ScreenView({ screenId }: { screenId: string }) {
  const statusQuery = useQuery({
    queryKey: ["screen", screenId, "status"],
    queryFn: () => api.getScreen(screenId),
    refetchInterval: (q) => {
      const data = q.state.data;
      return data && TERMINAL.includes(data.status) ? false : POLL_INTERVAL_MS;
    },
  });

  if (statusQuery.isPending) {
    return <Skeleton className="h-96 w-full" />;
  }

  if (statusQuery.isError) {
    const err = statusQuery.error;
    const detail = err instanceof ApiError ? err.detail : err.message;
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="text-destructive">
            Failed to load screen
          </CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          {detail}
        </CardContent>
      </Card>
    );
  }

  const screen = statusQuery.data;
  const isDone = screen.status === "done";

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex flex-wrap items-center gap-2 text-2xl font-semibold tracking-tight">
            Screen against{" "}
            <span className="font-mono">{screen.uniprot_accession}</span>
            <ScreenModeBadge mode={screen.progress?.screen_mode ?? null} />
          </h1>
          <p className="text-xs text-muted-foreground">
            {screen.selected_structure_id ? (
              <>
                Structure{" "}
                <span className="font-mono">
                  {screen.selected_structure_id}
                </span>{" "}
                ·{" "}
              </>
            ) : null}
            id <span className="font-mono">{screen.screen_id.slice(0, 8)}</span>
          </p>
        </div>
        {isDone && <ExportButtons screenId={screen.screen_id} />}
      </header>

      {!isDone ? (
        <Card>
          <CardHeader>
            <CardTitle>Pipeline progress</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <ProgressStepper current={screen.status} />
            <ProgressMetrics screen={screen} />
            {screen.error_message && (
              <div className="rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">
                {screen.error_message}
              </div>
            )}
          </CardContent>
        </Card>
      ) : (
        <ScreenResults
          screenId={screen.screen_id}
          structureId={screen.selected_structure_id ?? null}
        />
      )}
    </div>
  );
}

function ScreenModeBadge({ mode }: { mode: string | null }) {
  if (!mode) return null;
  // "drug_repurposing_fda" — fired when the target had no ChEMBL bioactivity
  // records. The pipeline screened FDA-approved drugs against the structure
  // instead, so the result is a repurposing candidate list, not affinity-
  // ranked actives. UI distinguishes them so users don't read FDA hits as
  // "the most potent compounds for this target".
  if (mode === "drug_repurposing_fda") {
    return (
      <TooltipProvider delayDuration={150}>
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge variant="secondary" className="cursor-help text-xs font-normal">
              Drug repurposing
            </Badge>
          </TooltipTrigger>
          <TooltipContent className="max-w-xs">
            No ChEMBL bioactivity data for this target — screened the FDA-
            approved drug library against the structure instead. Hits are
            existing approved drugs that may bind, not affinity-ranked actives.
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
    );
  }
  if (mode === "known_actives") {
    return (
      <Badge variant="outline" className="text-xs font-normal">
        Known actives
      </Badge>
    );
  }
  return null;
}

function ProgressMetrics({
  screen,
}: {
  screen: { progress: { compounds_total: number; compounds_processed: number; cache_hits: number; eta_seconds?: number | null } };
}) {
  const { progress } = screen;
  const pct =
    progress.compounds_total > 0
      ? Math.round(
          (progress.compounds_processed / progress.compounds_total) * 100,
        )
      : 0;
  return (
    <div className="grid gap-3 rounded-md border bg-muted/20 p-4 sm:grid-cols-4">
      <Metric label="Compounds" value={`${progress.compounds_processed} / ${progress.compounds_total}`} />
      <Metric label="Progress" value={`${pct}%`} />
      <Metric label="Cache hits" value={String(progress.cache_hits)} />
      <Metric
        label="ETA"
        value={
          progress.eta_seconds
            ? formatEta(progress.eta_seconds)
            : "—"
        }
      />
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs uppercase tracking-wide text-muted-foreground">
        {label}
      </div>
      <div className="font-mono text-lg">{value}</div>
    </div>
  );
}

function formatEta(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}m ${s}s`;
}

function ScreenResults({
  screenId,
  structureId,
}: {
  screenId: string;
  structureId: string | null;
}) {
  const resultsQuery = useQuery({
    queryKey: ["screen", screenId, "results"],
    queryFn: () => api.getScreenResults(screenId),
  });

  const top5 = useMemo<ResultRow[]>(
    () => resultsQuery.data?.rows.slice(0, 5) ?? [],
    [resultsQuery.data],
  );
  const poseSdfs = useMemo(
    () =>
      top5
        .map((r) => r.top_pose.pose_sdf)
        .filter((s): s is string => typeof s === "string" && s.length > 0),
    [top5],
  );
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const visibleRanks = useMemo(() => {
    const all = new Set<number>();
    for (let i = 1; i <= top5.length; i++) all.add(i);
    for (const r of hidden) all.delete(r);
    return all;
  }, [hidden, top5.length]);

  const receptorUrl = structureId
    ? `${API_BASE}/v1/screens/${encodeURIComponent(screenId)}/receptor.pdb`
    : undefined;

  if (resultsQuery.isPending) return <Skeleton className="h-96 w-full" />;
  if (resultsQuery.isError)
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="text-destructive">
            Failed to load results
          </CardTitle>
        </CardHeader>
        <CardContent className="text-sm">
          {resultsQuery.error instanceof ApiError
            ? resultsQuery.error.detail
            : resultsQuery.error.message}
        </CardContent>
      </Card>
    );

  const rows = resultsQuery.data.rows;
  if (rows.length === 0) {
    return (
      <Card>
        <CardContent className="py-12 text-center text-sm text-muted-foreground">
          The pipeline finished but no compounds passed filters. Try a larger
          max-compounds budget or a different structure.
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <CardTitle>Top-5 poses (3D)</CardTitle>
          <PoseToggle top5={top5} hidden={hidden} setHidden={setHidden} />
        </CardHeader>
        <CardContent>
          <div className="h-[480px]">
            <MolstarViewer
              receptorUrl={receptorUrl}
              poseSdfs={poseSdfs}
              visibleRanks={visibleRanks}
              className="h-full"
            />
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Ranked compounds</CardTitle>
        </CardHeader>
        <CardContent>
          <ResultsTable rows={rows} />
        </CardContent>
      </Card>
    </div>
  );
}

function PoseToggle({
  top5,
  hidden,
  setHidden,
}: {
  top5: ResultRow[];
  hidden: Set<number>;
  setHidden: (s: Set<number>) => void;
}) {
  const colors = ["bg-emerald-500", "bg-blue-500", "bg-purple-500", "bg-orange-500", "bg-red-500"];
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {top5.map((row, i) => {
        const rank = i + 1;
        const isHidden = hidden.has(rank);
        return (
          <button
            key={row.compound.chembl_id}
            type="button"
            onClick={() => {
              const next = new Set(hidden);
              if (isHidden) next.delete(rank);
              else next.add(rank);
              setHidden(next);
            }}
            className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition-opacity ${isHidden ? "opacity-40" : ""}`}
            title={row.compound.chembl_id}
          >
            <span className={`h-2 w-2 rounded-full ${colors[i] ?? "bg-zinc-400"}`} />
            #{rank}
          </button>
        );
      })}
    </div>
  );
}

function ExportButtons({ screenId }: { screenId: string }) {
  return (
    <div className="flex flex-wrap gap-2">
      {(["csv", "sdf", "pdb"] as const).map((fmt) => (
        <Button key={fmt} asChild variant="outline" size="sm" className="gap-2">
          <a href={api.exportUrl(screenId, fmt)} download>
            <Download className="h-3.5 w-3.5" /> {fmt.toUpperCase()}
          </a>
        </Button>
      ))}
      <Button asChild size="sm" className="gap-2">
        <a href={api.exportUrl(screenId, "pdf")} download>
          <FileText className="h-3.5 w-3.5" /> PDF report
        </a>
      </Button>
    </div>
  );
}
