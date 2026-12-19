"use client";

/**
 * The honesty strip that rides under every result in the demo.
 *
 * Every response from `/v1/demo/*` carries where its numbers came from, which
 * backend produced them, whether a precompute is still missing, and free-text
 * notes. This component renders all of it, unabridged.
 *
 * The notes are not decoration. They are the only channel through which
 * "this structure is a hypothesis" or "the thermal ceiling excluded every
 * technique" reaches the person watching, and a demo that hides them looks more
 * confident than it has any right to be. So they are always visible - not behind
 * a disclosure triangle, not truncated.
 */

import { AlertTriangle, Database, Cloud, HardDrive, CircleSlash } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { useI18n, type Dict } from "@/lib/demo-i18n";
import type { DemoMeta } from "@/lib/demo-schemas";

const SOURCE_ICON = {
  curated_demo: Database,
  cache: HardDrive,
  live_inference: Cloud,
  unavailable: CircleSlash,
} as const;

const SOURCE_KEY: Record<DemoMeta["data_source"], keyof Dict> = {
  curated_demo: "source_curated_demo",
  cache: "source_cache",
  live_inference: "source_live_inference",
  unavailable: "source_unavailable",
};

export function ProvenanceStrip({
  meta,
  className,
}: {
  meta: DemoMeta;
  className?: string;
}) {
  const { t } = useI18n();
  const Icon = SOURCE_ICON[meta.data_source];

  return (
    <div
      className={cn(
        "space-y-2 rounded-md border bg-muted/30 px-3 py-2 text-xs",
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
        <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
          <Icon className="h-3.5 w-3.5" aria-hidden />
          {t(SOURCE_KEY[meta.data_source])}
        </span>
        <span aria-hidden>·</span>
        <code className="rounded bg-background px-1 py-0.5">{meta.backend}</code>
        {meta.runtime_ms > 0 && (
          <>
            <span aria-hidden>·</span>
            <span>
              {t("computedIn")} {meta.runtime_ms} ms
            </span>
          </>
        )}
        {meta.pending_precompute && (
          <Badge variant="warning" className="font-normal">
            {t("pendingPrecompute")}
          </Badge>
        )}
      </div>

      {meta.notes.length > 0 && (
        <ul className="space-y-1 text-muted-foreground">
          {meta.notes.map((note, index) => (
            <li key={index} className="flex gap-1.5">
              <span aria-hidden className="select-none">
                ·
              </span>
              <span>{note}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * A loud, unmissable warning. Used for the two claims that would do real damage
 * if a viewer took them for facts: a structure that was never isolated, and a
 * model prediction made outside its applicability domain.
 */
export function HonestyWarning({
  title,
  body,
  tone = "warning",
}: {
  title: string;
  body: string;
  tone?: "warning" | "critical";
}) {
  return (
    <div
      role="note"
      className={cn(
        "flex gap-2 rounded-md border-l-4 px-3 py-2 text-sm",
        tone === "critical"
          ? "border-l-[var(--viz-status-critical)] bg-red-50 dark:bg-red-950/30"
          : "border-l-[var(--viz-status-warning)] bg-amber-50 dark:bg-amber-950/30",
      )}
    >
      <AlertTriangle
        className="mt-0.5 h-4 w-4 shrink-0"
        style={{
          color:
            tone === "critical"
              ? "var(--viz-status-critical)"
              : "var(--viz-status-warning)",
        }}
        aria-hidden
      />
      <div>
        <p className="font-medium">{title}</p>
        <p className="text-muted-foreground">{body}</p>
      </div>
    </div>
  );
}
