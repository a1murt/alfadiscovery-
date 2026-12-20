"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { z } from "zod";
import { Search } from "lucide-react";
import { api } from "@/lib/api";
import type { DiseaseSearchHit, TargetSearchHit } from "@/lib/schemas";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

const formSchema = z.object({
  query: z.string().min(1, "Enter a query"),
});
type FormValues = z.infer<typeof formSchema>;

type Mode = "target" | "disease";

const MODE_COPY: Record<Mode, { placeholder: string; helper: string; emptyHint: string }> = {
  target: {
    placeholder: "Enter protein target (e.g., EGFR, P00533, BRAF)",
    helper: "Search a protein by gene symbol or UniProt accession.",
    emptyHint:
      "No matches. Try a UniProt accession (e.g. P00533) or a gene symbol (e.g. EGFR).",
  },
  disease: {
    placeholder: "Enter a disease (e.g., psoriasis, NSCLC, MONDO_0005083)",
    helper:
      "Search Open Targets — pick a disease to see top-ranked druggable targets.",
    emptyHint:
      "No matches. Try a disease name (e.g. psoriasis) or an ontology id (e.g. MONDO_0005083).",
  },
};

export function TargetSearch() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("target");
  const [targetHits, setTargetHits] = useState<TargetSearchHit[] | null>(null);
  const [diseaseHits, setDiseaseHits] = useState<DiseaseSearchHit[] | null>(
    null,
  );

  const form = useForm<FormValues>({
    resolver: zodResolver(formSchema),
    defaultValues: { query: "" },
  });

  const targetSearch = useMutation({
    mutationFn: (query: string) => api.searchTargets(query, 10),
    onSuccess: (data) => setTargetHits(data.hits),
    onError: () => setTargetHits([]),
  });

  const diseaseSearch = useMutation({
    mutationFn: (query: string) => api.searchDiseases(query, 10),
    onSuccess: (data) => setDiseaseHits(data.hits),
    onError: () => setDiseaseHits([]),
  });

  const search = mode === "target" ? targetSearch : diseaseSearch;

  function onSubmit(values: FormValues) {
    const q = values.query.trim();
    setTargetHits(null);
    setDiseaseHits(null);
    // Quick path: typed accession or EFO id → route directly without a search.
    if (mode === "target" && /^[OPQ]\d[A-Z0-9]{3}\d$|^[A-NR-Z]\d[A-Z0-9]{3}\d$/i.test(q)) {
      router.push(`/targets/${q.toUpperCase()}`);
      return;
    }
    if (mode === "disease" && /^[A-Z]+_\d+$/i.test(q)) {
      router.push(`/diseases/${q.toUpperCase()}`);
      return;
    }
    search.mutate(q);
  }

  function switchMode(next: Mode) {
    setMode(next);
    setTargetHits(null);
    setDiseaseHits(null);
    form.reset({ query: "" });
  }

  const copy = MODE_COPY[mode];

  return (
    <div className="w-full max-w-2xl space-y-4">
      <div role="tablist" className="flex w-fit gap-1 rounded-md border bg-muted/40 p-1">
        {(["target", "disease"] as const).map((m) => (
          <button
            key={m}
            type="button"
            role="tab"
            aria-selected={mode === m}
            onClick={() => switchMode(m)}
            className={cn(
              "rounded px-4 py-1.5 text-sm font-medium transition-colors",
              mode === m
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {m === "target" ? "Target" : "Disease"}
          </button>
        ))}
      </div>

      <form onSubmit={form.handleSubmit(onSubmit)} className="flex gap-2">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            {...form.register("query")}
            placeholder={copy.placeholder}
            className="h-14 pl-10 text-base"
            autoFocus
          />
        </div>
        <Button
          type="submit"
          size="xl"
          disabled={search.isPending}
        >
          {search.isPending ? "Searching..." : "Search"}
        </Button>
      </form>
      <p className="text-xs text-muted-foreground">{copy.helper}</p>

      {form.formState.errors.query && (
        <p className="text-sm text-destructive">
          {form.formState.errors.query.message}
        </p>
      )}

      {search.isPending && (
        <div className="space-y-2">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-16 w-full" />
          ))}
        </div>
      )}

      {search.isError && (
        <div className="rounded-md border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
          Search failed. Please try again.
        </div>
      )}

      {mode === "target" &&
        targetHits &&
        (targetHits.length === 0 ? (
          <div className="rounded-md border bg-muted/30 p-6 text-center text-sm text-muted-foreground">
            {copy.emptyHint}
          </div>
        ) : (
          <ul className="divide-y rounded-md border bg-card">
            {targetHits.map((hit) => (
              <li key={hit.uniprot_accession}>
                <button
                  type="button"
                  onClick={() =>
                    router.push(`/targets/${hit.uniprot_accession}`)
                  }
                  className="flex w-full items-center justify-between gap-4 px-4 py-3 text-left transition-colors hover:bg-accent"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-semibold">
                        {hit.uniprot_accession}
                      </span>
                      {hit.gene_name && (
                        <span className="rounded bg-muted px-1.5 py-0.5 text-xs font-medium">
                          {hit.gene_name}
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 text-sm text-muted-foreground">
                      {hit.protein_name}
                    </div>
                    {hit.organism && (
                      <div className="text-xs italic text-muted-foreground">
                        {hit.organism}
                      </div>
                    )}
                  </div>
                  <span className="text-xs text-muted-foreground">→</span>
                </button>
              </li>
            ))}
          </ul>
        ))}

      {mode === "disease" &&
        diseaseHits &&
        (diseaseHits.length === 0 ? (
          <div className="rounded-md border bg-muted/30 p-6 text-center text-sm text-muted-foreground">
            {copy.emptyHint}
          </div>
        ) : (
          <ul className="divide-y rounded-md border bg-card">
            {diseaseHits.map((hit) => (
              <li key={hit.efo_id}>
                <button
                  type="button"
                  onClick={() => router.push(`/diseases/${hit.efo_id}`)}
                  className="flex w-full items-center justify-between gap-4 px-4 py-3 text-left transition-colors hover:bg-accent"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{hit.name}</span>
                      <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                        {hit.efo_id}
                      </span>
                    </div>
                    {hit.description && (
                      <div className="mt-0.5 line-clamp-2 text-sm text-muted-foreground">
                        {hit.description}
                      </div>
                    )}
                    {hit.therapeutic_areas.length > 0 && (
                      <div className="mt-1 flex flex-wrap gap-1">
                        {hit.therapeutic_areas.slice(0, 4).map((ta) => (
                          <span
                            key={ta}
                            className="rounded-full border px-2 py-0.5 text-xs text-muted-foreground"
                          >
                            {ta}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                  <span className="text-xs text-muted-foreground">→</span>
                </button>
              </li>
            ))}
          </ul>
        ))}
    </div>
  );
}
