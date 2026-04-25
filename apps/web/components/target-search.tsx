"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { z } from "zod";
import { Search } from "lucide-react";
import { api } from "@/lib/api";
import type { TargetSearchHit } from "@/lib/schemas";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";

const formSchema = z.object({
  query: z.string().min(1, "Enter a target"),
});
type FormValues = z.infer<typeof formSchema>;

export function TargetSearch() {
  const router = useRouter();
  const [hits, setHits] = useState<TargetSearchHit[] | null>(null);

  const form = useForm<FormValues>({
    resolver: zodResolver(formSchema),
    defaultValues: { query: "" },
  });

  const search = useMutation({
    mutationFn: (query: string) => api.searchTargets(query, 10),
    onSuccess: (data) => setHits(data.hits),
    onError: () => setHits([]),
  });

  function onSubmit(values: FormValues) {
    setHits(null);
    search.mutate(values.query.trim());
  }

  return (
    <div className="w-full max-w-2xl space-y-4">
      <form onSubmit={form.handleSubmit(onSubmit)} className="flex gap-2">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            {...form.register("query")}
            placeholder="Enter protein target (e.g., EGFR, P00533, BRAF)"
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

      {hits && hits.length === 0 && !search.isPending && (
        <div className="rounded-md border bg-muted/30 p-6 text-center text-sm text-muted-foreground">
          No matches. Try a UniProt accession (e.g.{" "}
          <code className="rounded bg-background px-1 py-0.5">P00533</code>) or
          a gene symbol (e.g. <code>EGFR</code>).
        </div>
      )}

      {hits && hits.length > 0 && (
        <ul className="divide-y rounded-md border bg-card">
          {hits.map((hit) => (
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
      )}
    </div>
  );
}
