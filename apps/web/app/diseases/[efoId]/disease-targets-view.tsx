"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, RefreshCw } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

export function DiseaseTargetsView({ efoId }: { efoId: string }) {
  const q = useQuery({
    queryKey: ["disease", efoId],
    queryFn: () => api.getDiseaseTargets(efoId, 25),
  });

  if (q.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }

  if (q.isError) {
    const err = q.error;
    const detail = err instanceof ApiError ? err.detail : err.message;
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="text-destructive">
            Failed to load disease targets
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          <p className="text-muted-foreground">{detail}</p>
          <Button
            variant="outline"
            onClick={() => q.refetch()}
            className="gap-2"
          >
            <RefreshCw className="h-4 w-4" /> Retry
          </Button>
        </CardContent>
      </Card>
    );
  }

  const data = q.data;
  return (
    <div className="space-y-6">
      <header className="space-y-2">
        <div className="flex items-baseline gap-2">
          <h1 className="text-2xl font-semibold tracking-tight">
            {data.disease_name ?? data.efo_id}
          </h1>
          <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs text-muted-foreground">
            {data.efo_id}
          </span>
          <a
            href={`https://platform.opentargets.org/disease/${data.efo_id}/associations`}
            target="_blank"
            rel="noopener noreferrer"
            className="ml-auto inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            title="Open in Open Targets Platform"
          >
            Open Targets <ExternalLink className="h-3 w-3" />
          </a>
        </div>
        <p className="text-sm text-muted-foreground">
          Top {data.rows.length} of {data.total.toLocaleString()} targets ranked
          by Open Targets composite score. Pick a target to fetch its structure
          and run a virtual screen.
        </p>
      </header>

      {data.rows.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            Open Targets has no associated targets for this disease.
          </CardContent>
        </Card>
      ) : (
        <ul className="divide-y rounded-md border bg-card">
          {data.rows.map((row: typeof data.rows[number]) => {
            const screenable = !!row.uniprot_accession;
            const inner = (
              <>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-semibold">
                      {row.approved_symbol || row.ensembl_id}
                    </span>
                    {row.uniprot_accession ? (
                      <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                        {row.uniprot_accession}
                      </span>
                    ) : (
                      <span className="rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                        non-protein
                      </span>
                    )}
                  </div>
                  {row.approved_name && (
                    <div className="mt-0.5 text-sm text-muted-foreground">
                      {row.approved_name}
                    </div>
                  )}
                </div>
                <div className="flex items-center gap-3">
                  <ScoreBar score={row.score} />
                  <span className="font-mono text-sm tabular-nums">
                    {row.score.toFixed(3)}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {screenable ? "→" : "—"}
                  </span>
                </div>
              </>
            );
            return (
              <li key={row.ensembl_id}>
                {screenable ? (
                  <Link
                    href={`/targets/${row.uniprot_accession}`}
                    className="flex w-full items-center justify-between gap-4 px-4 py-3 transition-colors hover:bg-accent"
                  >
                    {inner}
                  </Link>
                ) : (
                  <div
                    className="flex w-full items-center justify-between gap-4 px-4 py-3 opacity-60"
                    title="No UniProt accession — not screenable in dockbench."
                  >
                    {inner}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function ScoreBar({ score }: { score: number }) {
  // Open Targets composite scores are in [0, 1].
  const pct = Math.max(0, Math.min(1, score)) * 100;
  return (
    <div
      className="hidden h-1.5 w-32 overflow-hidden rounded-full bg-muted sm:block"
      aria-hidden
    >
      <div
        className="h-full bg-primary transition-all"
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}
