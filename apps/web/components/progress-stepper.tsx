import { Check, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ScreenStatus } from "@/lib/schemas";

const STEPS: { id: ScreenStatus; label: string }[] = [
  { id: "queued", label: "Queued" },
  { id: "resolving", label: "Loading target and structure" },
  { id: "fetching", label: "Fetching known actives (ChEMBL)" },
  { id: "prepping", label: "Filtering and preparing ligands" },
  { id: "docking", label: "Docking into the pocket (GNINA)" },
  { id: "rescoring", label: "Saving poses" },
  { id: "validating", label: "Predicting ADMET properties" },
  { id: "done", label: "Done" },
];

export function ProgressStepper({ current }: { current: ScreenStatus }) {
  if (current === "failed") {
    return (
      <div className="rounded-md border border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">
        Screen failed. See error below.
      </div>
    );
  }
  const idx = STEPS.findIndex((s) => s.id === current);
  return (
    <ol className="space-y-2">
      {STEPS.map((step, i) => {
        const done = i < idx || current === "done";
        const active = i === idx && current !== "done";
        return (
          <li
            key={step.id}
            className={cn(
              "flex items-center gap-3 rounded-md border p-3 text-sm",
              active && "border-primary bg-primary/5",
              done && !active && "border-emerald-200 bg-emerald-50/40 dark:bg-emerald-950/20",
            )}
          >
            <span
              className={cn(
                "flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-medium",
                done && "bg-emerald-600 text-white",
                active && "bg-primary text-primary-foreground",
                !done && !active && "bg-muted text-muted-foreground",
              )}
            >
              {done ? (
                <Check className="h-3.5 w-3.5" />
              ) : active ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                i + 1
              )}
            </span>
            <span className={cn("flex-1", !active && !done && "text-muted-foreground")}>
              {step.label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
