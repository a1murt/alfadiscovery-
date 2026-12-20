"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Download,
  FileText,
  FlaskConical,
} from "lucide-react";

import { api, API_BASE, ApiError } from "@/lib/api";
import type {
  ResultRow,
  ScreenProgress,
  ScreenStatus,
  ScreenStatusResponse,
} from "@/lib/schemas";
import { POSE_COLORS } from "@/lib/pose-colors";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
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
    // Keep polling in a background tab so the tab title and the finish
    // notification still update while the user is elsewhere.
    refetchIntervalInBackground: true,
  });
  const screen = statusQuery.data;
  useScreenTitle(screen?.status, screen?.uniprot_accession);
  useFinishNotification(screen?.status, screen?.uniprot_accession);

  if (statusQuery.isPending) {
    return <Skeleton className="h-96 w-full" />;
  }

  // One failed poll while data is already on screen just waits for the next.
  if (!screen) {
    const err = statusQuery.error;
    const detail = err instanceof ApiError ? err.detail : err?.message;
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="text-destructive">Failed to load screen</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">{detail}</CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex flex-wrap items-center gap-2 text-2xl font-semibold tracking-tight">
            Screen against{" "}
            <span className="font-mono">{screen.uniprot_accession}</span>
            <ScreenModeBadge mode={screen.progress.screen_mode ?? null} />
          </h1>
          <p className="text-xs text-muted-foreground">
            {screen.selected_structure_id ? (
              <>
                Structure{" "}
                <span className="font-mono">{screen.selected_structure_id}</span> ·{" "}
              </>
            ) : null}
            id <span className="font-mono">{screen.screen_id.slice(0, 8)}</span>
          </p>
        </div>
        {screen.status === "done" && <ExportButtons screenId={screen.screen_id} />}
      </header>

      {screen.status === "done" ? (
        <ScreenResults screen={screen} />
      ) : screen.status === "failed" ? (
        <FailedCard screen={screen} />
      ) : (
        <ProgressCard screen={screen} />
      )}
    </div>
  );
}

function useScreenTitle(status?: ScreenStatus, accession?: string) {
  useEffect(() => {
    if (!status || !accession) return;
    const prefix =
      status === "done" ? "✓ Ready" : status === "failed" ? "✕ Failed" : "⏳ Running";
    const previous = document.title;
    document.title = `${prefix} · ${accession} — dockbench`;
    return () => {
      document.title = previous;
    };
  }, [status, accession]);
}

function useFinishNotification(status?: ScreenStatus, accession?: string) {
  const previous = useRef(status);
  useEffect(() => {
    const was = previous.current;
    previous.current = status;
    if (!status || !was || TERMINAL.includes(was) || !TERMINAL.includes(status)) return;
    if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
    new Notification(
      status === "done"
        ? `Screen for ${accession} is ready`
        : `Screen for ${accession} did not finish`,
      {
        body:
          status === "done"
            ? "Ranked compounds and 3D poses are waiting."
            : "Open the page to see what went wrong.",
      },
    );
  }, [status, accession]);
}

function ProgressCard({ screen }: { screen: ScreenStatusResponse }) {
  const p = screen.progress;
  const docking = screen.status === "docking";
  return (
    <Card>
      <CardHeader>
        <CardTitle>Pipeline progress</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <ProgressStepper current={screen.status} />
        <div
          className="grid gap-3 rounded-md border bg-muted/20 p-4 sm:grid-cols-3"
          aria-live="polite"
        >
          <Metric label="Known actives" value={p.compounds_total ? String(p.compounds_total) : "—"} />
          <Metric
            label="Docked"
            value={
              p.compounds_passed_filters
                ? `${p.compounds_docked} / ${p.compounds_passed_filters}`
                : "—"
            }
          />
          <Metric
            label="Time left"
            value={
              p.eta_seconds
                ? `≈ ${formatMinutes(p.eta_seconds)}`
                : docking
                  ? "estimating…"
                  : "—"
            }
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted-foreground">
            You can close this tab — the screen keeps running on the server and
            stays in{" "}
            <Link href="/screens" className="underline underline-offset-4">
              History
            </Link>
            .
          </p>
          <NotifyButton />
        </div>
      </CardContent>
    </Card>
  );
}

function FailedCard({ screen }: { screen: ScreenStatusResponse }) {
  return (
    <Card className="border-destructive/40">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-destructive">
          <AlertTriangle className="h-5 w-5" aria-hidden /> The screen did not finish
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <p>{screen.error_message ?? "Something went wrong while running this screen."}</p>
        <Button asChild variant="outline" className="gap-2">
          <Link href={`/targets/${screen.uniprot_accession}`}>
            <ArrowLeft className="h-4 w-4" aria-hidden /> Back to the target to try again
          </Link>
        </Button>
      </CardContent>
    </Card>
  );
}

function NotifyButton() {
  // Resolved after mount: Notification doesn't exist during server render.
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">(
    "unsupported",
  );
  useEffect(() => {
    if ("Notification" in window) setPermission(Notification.permission);
  }, []);

  if (permission === "unsupported" || permission === "denied") return null;
  if (permission === "granted") {
    return (
      <p className="text-xs text-muted-foreground">
        You&apos;ll get a browser notification when it finishes.
      </p>
    );
  }
  return (
    <Button
      variant="outline"
      size="sm"
      onClick={async () => setPermission(await Notification.requestPermission())}
    >
      Notify me when it&apos;s done
    </Button>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className="font-mono text-lg">{value}</div>
    </div>
  );
}

function formatMinutes(seconds: number): string {
  return seconds < 60 ? "<1 min" : `${Math.round(seconds / 60)} min`;
}

function ScreenResults({ screen }: { screen: ScreenStatusResponse }) {
  const screenId = screen.screen_id;
  const resultsQuery = useQuery({
    queryKey: ["screen", screenId, "results"],
    queryFn: () => api.getScreenResults(screenId),
  });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const viewerRef = useRef<HTMLDivElement | null>(null);

  const rows = useMemo<ResultRow[]>(
    () => resultsQuery.data?.rows ?? [],
    [resultsQuery.data],
  );
  const top5 = useMemo(() => rows.slice(0, 5), [rows]);
  const selectedRow = useMemo(
    () => rows.find((r) => r.compound.chembl_id === selectedId) ?? null,
    [rows, selectedId],
  );
  // One pose when a compound is selected, the top 5 otherwise.
  const shown = useMemo(
    () => (selectedRow ? [selectedRow] : top5),
    [selectedRow, top5],
  );
  const poseSdfs = useMemo(
    () => shown.map((r) => r.top_pose.pose_sdf).filter((s): s is string => !!s),
    [shown],
  );
  const visibleRanks = useMemo(() => {
    const all = new Set<number>();
    for (let i = 1; i <= poseSdfs.length; i++) {
      if (selectedRow || !hidden.has(i)) all.add(i);
    }
    return all;
  }, [hidden, poseSdfs.length, selectedRow]);

  const receptorUrl = screen.selected_structure_id
    ? `${API_BASE}/v1/screens/${encodeURIComponent(screenId)}/receptor.pdb`
    : undefined;

  function select(chemblId: string) {
    setSelectedId((current) => (current === chemblId ? null : chemblId));
    viewerRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  if (resultsQuery.isPending) return <Skeleton className="h-96 w-full" />;
  if (resultsQuery.isError) {
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="text-destructive">Failed to load results</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          {resultsQuery.error instanceof ApiError
            ? resultsQuery.error.detail
            : resultsQuery.error.message}
        </CardContent>
      </Card>
    );
  }

  if (rows.length === 0) {
    return (
      <Card>
        <CardContent className="py-12 text-center text-sm text-muted-foreground">
          {emptyExplanation(screen.progress)}
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <ResultsNotes
        progress={screen.progress}
        structureId={screen.selected_structure_id ?? null}
        dockedCount={rows.length}
      />

      <div ref={viewerRef} className="scroll-mt-4">
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0">
            <div>
              <CardTitle>
                {selectedRow
                  ? `Pose of ${selectedRow.compound.chembl_id}`
                  : "Top-5 poses (3D)"}
              </CardTitle>
              <p className="mt-1 text-xs text-muted-foreground">
                {selectedRow
                  ? "Best-scoring pose for this compound. Click its row again to go back to the top 5."
                  : "Click any compound in the table to see its pose."}
              </p>
            </div>
            {selectedRow ? (
              <Button variant="outline" size="sm" onClick={() => setSelectedId(null)}>
                Show top 5
              </Button>
            ) : (
              <PoseToggle top5={top5} hidden={hidden} setHidden={setHidden} />
            )}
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
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Ranked compounds</CardTitle>
        </CardHeader>
        <CardContent>
          <ResultsTable rows={rows} selectedId={selectedId} onSelect={select} />
        </CardContent>
      </Card>
    </div>
  );
}

function emptyExplanation(p: ScreenProgress): string {
  if (p.compounds_total === 0) {
    return "No compounds were found for this target — neither measured actives in ChEMBL nor the FDA-approved set.";
  }
  if (p.compounds_passed_filters === 0) {
    return `None of the ${p.compounds_total} compounds passed the drug-likeness filters (Lipinski, QED ≥ 0.4, PAINS, synthetic accessibility).`;
  }
  return "Docking produced no poses for this screen. Please run it again.";
}

function ResultsNotes({
  progress: p,
  structureId,
  dockedCount,
}: {
  progress: ScreenProgress;
  structureId: string | null;
  dockedCount: number;
}) {
  const site =
    p.site_source === "native_ligand" && p.site_ligand
      ? `the pocket of the co-crystallised ligand ${p.site_ligand}`
      : p.site_source === "probe_pose"
        ? "a pocket located by blind docking"
        : p.site_source === "whole_protein"
          ? "the whole protein surface"
          : null;

  return (
    <div className="space-y-3">
      {p.docking_backend === "fake" && (
        <Notice tone="warning" title="Placeholder scores, not docking results">
          Docking is not configured on this server, so the scores and poses below
          are synthetic placeholders.
        </Notice>
      )}
      {p.screen_mode === "drug_repurposing_fda" && (
        <Notice tone="info" title="Drug-repurposing screen">
          This target has no measured activity in ChEMBL, so FDA-approved drugs
          were docked instead. Hits are approved drugs that may bind — not
          affinity-ranked actives.
        </Notice>
      )}
      {p.site_source === "whole_protein" && (
        <Notice tone="warning" title="No known pocket on this structure">
          The search box covers the whole protein, so poses can land anywhere on
          the surface. A co-crystal structure gives far more reliable rankings.
        </Notice>
      )}
      <p className="text-sm leading-relaxed text-muted-foreground">
        {dockedCount} of {p.compounds_total} compounds docked
        {structureId ? ` into ${structureId}` : ""}
        {site ? `, targeting ${site}` : ""}.
        {p.compounds_rejected_filters > 0 &&
          ` ${p.compounds_rejected_filters} were dropped by drug-likeness filters (Lipinski, QED ≥ 0.4, PAINS, synthetic accessibility)`}
        {p.compounds_prep_failed > 0 &&
          `${p.compounds_rejected_filters > 0 ? " and" : ""} ${p.compounds_prep_failed} could not be prepared in 3D`}
        {(p.compounds_rejected_filters > 0 || p.compounds_prep_failed > 0) && "."}
        {p.compounds_dock_failed > 0 && ` ${p.compounds_dock_failed} failed to dock.`}{" "}
        Docking ranks compounds by predicted fit — it does not measure binding.
      </p>
    </div>
  );
}

function Notice({
  tone,
  title,
  children,
}: {
  tone: "warning" | "info";
  title: string;
  children: ReactNode;
}) {
  const Icon = tone === "warning" ? AlertTriangle : FlaskConical;
  return (
    <div
      role="note"
      className={cn(
        "flex gap-3 rounded-md border p-3 text-sm",
        tone === "warning"
          ? "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100"
          : "border-sky-300 bg-sky-50 text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-100",
      )}
    >
      <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div>
        <p className="font-medium">{title}</p>
        <p className="mt-0.5 leading-relaxed">{children}</p>
      </div>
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
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {top5.map((row, i) => {
        const rank = i + 1;
        const isHidden = hidden.has(rank);
        return (
          <button
            key={row.compound.chembl_id}
            type="button"
            aria-pressed={!isHidden}
            onClick={() => {
              const next = new Set(hidden);
              if (isHidden) next.delete(rank);
              else next.add(rank);
              setHidden(next);
            }}
            className={cn(
              "flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition-opacity",
              isHidden && "opacity-40",
            )}
            title={`${row.compound.chembl_id} — rank ${rank}`}
          >
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: POSE_COLORS[i % POSE_COLORS.length] }}
              aria-hidden
            />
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
            <Download className="h-3.5 w-3.5" aria-hidden /> {fmt.toUpperCase()}
          </a>
        </Button>
      ))}
      <Button asChild size="sm" className="gap-2">
        <a href={api.exportUrl(screenId, "pdf")} download>
          <FileText className="h-3.5 w-3.5" aria-hidden /> PDF report
        </a>
      </Button>
    </div>
  );
}

function ScreenModeBadge({ mode }: { mode: string | null }) {
  if (mode === "drug_repurposing_fda") {
    return (
      <Badge variant="secondary" className="text-xs font-normal">
        Drug repurposing
      </Badge>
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
