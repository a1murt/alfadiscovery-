"use client";

import { ShieldCheck, ShieldAlert, ShieldQuestion } from "lucide-react";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

// ADMET payload comes from ToolUniverse (mims-harvard) and is
// schema-permissive on the wire. We dig out a handful of well-known keys
// for the badge + the full set for the tooltip. Anything else gets shown
// as raw key/value.

type Validation = Record<string, unknown> | null | undefined;

interface ToxRow {
  key: string;
  label: string;
  // higher = worse
  scoreCutoff: number;
}

const TOX_PROBES: ToxRow[] = [
  { key: "AMES", label: "AMES (mutagenicity)", scoreCutoff: 0.5 },
  { key: "DILI", label: "DILI (liver toxicity)", scoreCutoff: 0.5 },
  { key: "hERG", label: "hERG (cardiotoxicity)", scoreCutoff: 0.5 },
  { key: "Carcinogens_Lagunin", label: "Carcinogenicity", scoreCutoff: 0.5 },
  { key: "ClinTox", label: "Clinical toxicity", scoreCutoff: 0.5 },
];

function asNumber(v: unknown): number | null {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string") {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function readToxScore(payload: Record<string, unknown>, key: string): number | null {
  // ADMETAI returns either a flat dict or {endpoint: {value, ...}}; handle both.
  const raw = payload[key];
  if (raw == null) return null;
  if (typeof raw === "object") {
    const val = (raw as Record<string, unknown>).value ?? (raw as Record<string, unknown>).probability;
    return asNumber(val);
  }
  return asNumber(raw);
}

interface FlatPredictions {
  tox: { label: string; score: number }[];
  qedFromAdmet: number | null;
  bbb: number | null;
}

function flatten(validation: Validation): FlatPredictions {
  const tox: FlatPredictions["tox"] = [];
  let qedFromAdmet: number | null = null;
  let bbb: number | null = null;
  if (!validation) return { tox, qedFromAdmet, bbb };

  const toxPayload = (validation.toxicity as Record<string, unknown> | undefined) ?? {};
  const physchemPayload =
    (validation.physchem as Record<string, unknown> | undefined) ?? {};

  for (const probe of TOX_PROBES) {
    const v = readToxScore(toxPayload, probe.key);
    if (v !== null) tox.push({ label: probe.label, score: v });
  }
  const qed = asNumber(physchemPayload["QED"] ?? physchemPayload["qed"]);
  if (qed !== null) qedFromAdmet = qed;
  const bbbRaw = asNumber(physchemPayload["BBB_Martins"] ?? physchemPayload["BBB"]);
  if (bbbRaw !== null) bbb = bbbRaw;

  return { tox, qedFromAdmet, bbb };
}

export function AdmetBadge({ validation }: { validation: Validation }) {
  if (!validation || Object.keys(validation).length === 0) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <ShieldQuestion className="h-3.5 w-3.5" />—
          </span>
        </TooltipTrigger>
        <TooltipContent>No ADMET prediction yet (ToolUniverse).</TooltipContent>
      </Tooltip>
    );
  }

  const { tox } = flatten(validation);
  const flagged = tox.filter((t) => t.score >= 0.5);

  const Icon = flagged.length === 0 ? ShieldCheck : ShieldAlert;
  const tone =
    flagged.length === 0
      ? "text-emerald-700 dark:text-emerald-400"
      : flagged.length <= 1
        ? "text-amber-700 dark:text-amber-400"
        : "text-rose-700 dark:text-rose-400";

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          className={cn(
            "inline-flex cursor-help items-center gap-1 text-xs font-medium",
            tone,
          )}
        >
          <Icon className="h-3.5 w-3.5" />
          {flagged.length === 0 ? "clean" : `${flagged.length} flag`}
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-sm space-y-1.5 text-xs">
        <div className="font-medium">ToolUniverse ADMET</div>
        {tox.length === 0 ? (
          <div className="text-muted-foreground">
            No toxicity endpoints in payload.
          </div>
        ) : (
          <ul className="space-y-0.5">
            {tox.map((t) => (
              <li key={t.label} className="flex justify-between gap-3 tabular-nums">
                <span>{t.label}</span>
                <span
                  className={cn(
                    "font-mono",
                    t.score >= 0.5 && "text-rose-600 dark:text-rose-400",
                    t.score < 0.5 && "text-emerald-600 dark:text-emerald-400",
                  )}
                >
                  {t.score.toFixed(2)}
                </span>
              </li>
            ))}
          </ul>
        )}
        <div className="pt-1 text-[10px] text-muted-foreground">
          Scores ≥ 0.5 → likely positive. Source: ADMET-AI via mims-harvard
          /ToolUniverse.
        </div>
      </TooltipContent>
    </Tooltip>
  );
}
