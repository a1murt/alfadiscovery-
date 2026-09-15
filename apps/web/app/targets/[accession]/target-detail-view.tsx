"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Beaker, RefreshCw } from "lucide-react";

import { api, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Slider } from "@/components/ui/slider";
import { Label } from "@/components/ui/label";
import { TargetInfoCard } from "@/components/target-info-card";
import { StructurePicker } from "@/components/structure-picker";

export function TargetDetailView({ accession }: { accession: string }) {
  const router = useRouter();
  const [selectedStructureId, setSelectedStructureId] = useState<string | null>(
    null,
  );
  const [maxCompounds, setMaxCompounds] = useState(50);

  const targetQuery = useQuery({
    queryKey: ["target", accession],
    queryFn: () => api.resolveTarget(accession),
  });

  const createScreen = useMutation({
    mutationFn: (structureId: string) =>
      api.createScreen({
        uniprot_accession: accession,
        selected_structure_id: structureId,
        max_compounds: maxCompounds,
      }),
    onSuccess: (data) => router.push(`/screens/${data.screen_id}`),
  });

  if (targetQuery.isPending) {
    return (
      <div className="grid gap-6 lg:grid-cols-2">
        <Skeleton className="h-96" />
        <Skeleton className="h-96" />
      </div>
    );
  }

  if (targetQuery.isError) {
    const err = targetQuery.error;
    const detail = err instanceof ApiError ? err.detail : err.message;
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="text-destructive">
            Failed to resolve target
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          <p className="text-muted-foreground">{detail}</p>
          <Button
            variant="outline"
            onClick={() => targetQuery.refetch()}
            className="gap-2"
          >
            <RefreshCw className="h-4 w-4" /> Retry
          </Button>
        </CardContent>
      </Card>
    );
  }

  const target = targetQuery.data;
  // The best-ranked structure is the default until the user picks another.
  const structureId =
    selectedStructureId ?? target.structures[0]?.pdb_id ?? null;

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <TargetInfoCard target={target} />
      <Card>
        <CardHeader>
          <CardTitle>Pick a structure & screen</CardTitle>
        </CardHeader>
        <CardContent className="space-y-6">
          <StructurePicker
            structures={target.structures}
            selectedId={structureId}
            onSelect={setSelectedStructureId}
          />

          <div className="space-y-3 rounded-md border bg-muted/20 p-4">
            <div className="flex items-center justify-between">
              <Label htmlFor="max-compounds">Compounds to dock</Label>
              <span className="font-mono text-sm">{maxCompounds}</span>
            </div>
            <Slider
              id="max-compounds"
              min={10}
              max={100}
              step={10}
              value={[maxCompounds]}
              onValueChange={(v) => setMaxCompounds(v[0] ?? 50)}
            />
            <p className="text-xs text-muted-foreground">
              The most potent known actives from ChEMBL, docked into the
              selected structure. About {estimateMinutes(maxCompounds)} min
              for {maxCompounds} compounds.
            </p>
          </div>

          {createScreen.isError && (
            <div className="rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
              {createScreen.error instanceof ApiError
                ? createScreen.error.detail
                : "Failed to start screen."}
            </div>
          )}

          <p className="text-xs leading-relaxed text-muted-foreground">
            You&apos;ll get the compounds ranked by predicted binding, with 3D
            poses in the pocket and their measured ChEMBL activity alongside.
            If this target has no ChEMBL data, FDA-approved drugs are screened
            instead. You can close the tab — the screen keeps running and
            stays in History.
          </p>

          <Button
            size="lg"
            className="w-full gap-2"
            disabled={!structureId || createScreen.isPending}
            onClick={() => structureId && createScreen.mutate(structureId)}
          >
            <Beaker className="h-4 w-4" />
            {createScreen.isPending ? "Starting..." : "Run virtual screen"}
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}

// ~20 s per compound on the lab GPU with 3 in parallel, plus a minute of
// fetching and ligand preparation.
function estimateMinutes(compounds: number): number {
  return Math.max(2, Math.round((compounds * 20) / 3 / 60 + 1));
}
