"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Beaker } from "lucide-react";

import { api, ApiError } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function ScreenHistory() {
  const q = useQuery({
    queryKey: ["screens"],
    queryFn: api.listScreens,
  });

  if (q.isPending) {
    return (
      <div className="space-y-2">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-20 w-full" />
        ))}
      </div>
    );
  }

  if (q.isError) {
    return (
      <Card className="border-destructive/40">
        <CardContent className="py-6 text-sm text-muted-foreground">
          Failed to load history:{" "}
          {q.error instanceof ApiError ? q.error.detail : q.error.message}
        </CardContent>
      </Card>
    );
  }

  if (q.data.screens.length === 0) {
    return (
      <Card>
        <CardContent className="flex flex-col items-center gap-3 py-12 text-center">
          <Beaker className="h-8 w-8 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">
            You haven&apos;t run any screens yet.
          </p>
          <Button asChild>
            <Link href="/">Start a screen</Link>
          </Button>
        </CardContent>
      </Card>
    );
  }

  return (
    <ul className="divide-y rounded-md border bg-card">
      {q.data.screens.map((s) => (
        <li key={s.screen_id}>
          <Link
            href={`/screens/${s.screen_id}`}
            className="flex items-center justify-between px-4 py-3 transition-colors hover:bg-accent"
          >
            <div>
              <div className="flex items-center gap-2">
                <span className="font-mono text-sm font-semibold">
                  {s.uniprot_accession}
                </span>
                <StatusBadge status={s.status} />
              </div>
              <div className="mt-0.5 text-xs text-muted-foreground">
                started {new Date(s.created_at).toLocaleString()} ·{" "}
                {s.compounds_total} compound{s.compounds_total === 1 ? "" : "s"}
              </div>
            </div>
            <span className="text-xs text-muted-foreground">→</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function StatusBadge({ status }: { status: string }) {
  if (status === "done") return <Badge variant="success">done</Badge>;
  if (status === "failed") return <Badge variant="destructive">failed</Badge>;
  return <Badge variant="secondary">{status}</Badge>;
}
