"use client";

import { useMemo, useState, type ReactNode } from "react";
import { ArrowUpDown, ExternalLink, Info } from "lucide-react";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { AdmetBadge } from "@/components/admet-summary";
import type { ResultRow } from "@/lib/schemas";

type SortKey =
  | "rank"
  | "chembl_id"
  | "affinity"
  | "pose_score"
  | "vina"
  | "diffdock"
  | "activity"
  | "mw"
  | "qed";

type Direction = 1 | -1;

// First click on a column puts the best values on top.
const BEST_FIRST: Record<SortKey, Direction> = {
  rank: 1,
  chembl_id: 1,
  affinity: -1,
  pose_score: -1,
  vina: 1,
  diffdock: -1,
  activity: 1,
  mw: 1,
  qed: -1,
};

const HINTS = {
  affinity:
    "Predicted binding strength from GNINA's neural network, on a pK scale (7 ≈ 100 nM, 8 ≈ 10 nM). A model estimate, not a measurement: typical error is ±1–1.5 units, so differences under 1 are not meaningful. Compare within this screen only.",
  poseScore:
    "GNINA's confidence (0–1) that the pose itself is plausible. A low value means the placement is doubtful, whatever the affinity says.",
  vina: "AutoDock Vina score of the same pose. More negative = stronger predicted binding. A force-field estimate, not a measurement.",
  diffdock: "DiffDock-L confidence in the pose. Higher is more confident.",
  activity:
    "Best potency measured against this target, as reported to ChEMBL. The badge shows the assay type — IC50, Ki and Kd are not directly interchangeable.",
  mw: "Molecular weight, g/mol.",
  qed: "Quantitative estimate of drug-likeness (0–1). Compounds below 0.4 were filtered out before docking.",
};

export function ResultsTable({
  rows,
  selectedId,
  onSelect,
}: {
  rows: ResultRow[];
  selectedId?: string | null;
  onSelect?: (chemblId: string) => void;
}) {
  const [sort, setSort] = useState<{ key: SortKey; direction: Direction }>({
    key: "rank",
    direction: 1,
  });

  const hasVina = rows.some((r) => r.top_pose.vina_affinity_kcal_mol != null);
  const hasDiffdock = rows.some((r) => r.top_pose.diffdock_confidence != null);
  const hasActivity = rows.some((r) => r.compound.known_ic50_nm != null);
  const predictedColumns = 2 + (hasVina ? 1 : 0) + (hasDiffdock ? 1 : 0);

  const sorted = useMemo(() => {
    const indexed = rows.map((row, i) => ({ row, rank: i + 1 }));
    indexed.sort((a, b) => {
      const va = sortValue(a, sort.key);
      const vb = sortValue(b, sort.key);
      if (va === vb) return 0;
      if (va === null) return 1;
      if (vb === null) return -1;
      return va < vb ? -sort.direction : sort.direction;
    });
    return indexed;
  }, [rows, sort]);

  function toggleSort(key: SortKey) {
    setSort((prev) =>
      prev.key === key
        ? { key, direction: (prev.direction * -1) as Direction }
        : { key, direction: BEST_FIRST[key] },
    );
  }

  const head = (key: SortKey, label: string, hint?: string, className?: string) => (
    <SortableHead
      label={label}
      hint={hint}
      className={className}
      active={sort.key === key}
      direction={sort.direction}
      onClick={() => toggleSort(key)}
    />
  );

  return (
    <TooltipProvider delayDuration={200}>
      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead colSpan={2} />
              <GroupHead colSpan={predictedColumns}>Predicted by docking</GroupHead>
              {hasActivity && <GroupHead>Measured (ChEMBL)</GroupHead>}
              <GroupHead colSpan={3}>Properties</GroupHead>
            </TableRow>
            <TableRow>
              {head("rank", "#")}
              {head("chembl_id", "Compound")}
              {head("affinity", "CNN affinity", HINTS.affinity, "border-l")}
              {head("pose_score", "Pose score", HINTS.poseScore)}
              {hasVina && head("vina", "Vina, kcal/mol", HINTS.vina)}
              {hasDiffdock && head("diffdock", "DiffDock", HINTS.diffdock)}
              {hasActivity && head("activity", "Activity", HINTS.activity, "border-l")}
              {head("mw", "MW", HINTS.mw, "border-l")}
              {head("qed", "QED", HINTS.qed)}
              <TableHead>ADMET</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {sorted.map(({ row, rank }) => {
              const id = row.compound.chembl_id;
              const selected = id === selectedId;
              return (
                <TableRow
                  key={id}
                  aria-selected={onSelect ? selected : undefined}
                  tabIndex={onSelect ? 0 : undefined}
                  onClick={onSelect ? () => onSelect(id) : undefined}
                  onKeyDown={
                    onSelect
                      ? (e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            onSelect(id);
                          }
                        }
                      : undefined
                  }
                  className={cn(
                    onSelect &&
                      "cursor-pointer focus-visible:outline-2 focus-visible:outline-primary",
                    selected && "bg-primary/5 shadow-[inset_3px_0_0_var(--primary)]",
                  )}
                >
                  <TableCell className="font-mono tabular-nums">{rank}</TableCell>
                  <TableCell className="max-w-[18rem]">
                    <div className="flex items-center gap-1.5">
                      <a
                        href={`https://www.ebi.ac.uk/chembl/compound_report_card/${id}`}
                        target="_blank"
                        rel="noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex items-center gap-1 font-mono text-xs font-medium text-primary hover:underline"
                      >
                        {id}
                        <ExternalLink className="h-3 w-3" aria-hidden />
                      </a>
                      {row.compound.pains_flags.length > 0 && (
                        <Badge variant="warning">PAINS</Badge>
                      )}
                    </div>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <span className="mt-0.5 block cursor-help truncate font-mono text-xs text-muted-foreground">
                          {row.compound.canonical_smiles}
                        </span>
                      </TooltipTrigger>
                      <TooltipContent className="max-w-md break-all font-mono text-xs">
                        {row.compound.canonical_smiles}
                      </TooltipContent>
                    </Tooltip>
                  </TableCell>
                  <TableCell className="border-l text-right font-medium tabular-nums">
                    {fmt(row.top_pose.gnina_cnn_affinity, 1)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {fmt(row.top_pose.gnina_cnn_score, 2)}
                  </TableCell>
                  {hasVina && (
                    <TableCell className="text-right tabular-nums">
                      {fmt(row.top_pose.vina_affinity_kcal_mol, 1)}
                    </TableCell>
                  )}
                  {hasDiffdock && (
                    <TableCell className="text-right tabular-nums">
                      {fmt(row.top_pose.diffdock_confidence, 2)}
                    </TableCell>
                  )}
                  {hasActivity && (
                    <TableCell className="border-l text-right tabular-nums">
                      {row.compound.known_ic50_nm != null ? (
                        <span className="inline-flex items-center justify-end gap-1.5 whitespace-nowrap">
                          {formatActivity(row.compound.known_ic50_nm)}
                          {row.compound.activity_type && (
                            <Badge variant="outline" className="px-1 py-0 text-xs font-normal">
                              {row.compound.activity_type}
                            </Badge>
                          )}
                        </span>
                      ) : (
                        "—"
                      )}
                    </TableCell>
                  )}
                  <TableCell className="border-l text-right tabular-nums">
                    {fmt(row.compound.mw, 0)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {fmt(row.compound.qed, 2)}
                  </TableCell>
                  <TableCell>
                    <AdmetBadge validation={row.compound.validation} />
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
    </TooltipProvider>
  );
}

function GroupHead({
  colSpan,
  children,
}: {
  colSpan?: number;
  children: ReactNode;
}) {
  return (
    <TableHead
      colSpan={colSpan}
      className="h-7 border-l text-center text-xs font-medium uppercase tracking-wide text-muted-foreground"
    >
      {children}
    </TableHead>
  );
}

function SortableHead({
  label,
  hint,
  className,
  active,
  direction,
  onClick,
}: {
  label: string;
  hint?: string;
  className?: string;
  active: boolean;
  direction: Direction;
  onClick: () => void;
}) {
  return (
    <TableHead
      className={cn("whitespace-nowrap", className)}
      aria-sort={active ? (direction === 1 ? "ascending" : "descending") : "none"}
    >
      <span className="inline-flex items-center gap-1">
        <button
          type="button"
          onClick={onClick}
          className={cn(
            "inline-flex items-center gap-1 rounded hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary",
            active && "text-foreground",
          )}
        >
          {label}
          <ArrowUpDown
            className={cn("h-3 w-3 opacity-40", active && "opacity-100")}
            aria-hidden
          />
        </button>
        {hint && (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label={`About ${label}`}
                className="rounded text-muted-foreground hover:text-foreground"
              >
                <Info className="h-3.5 w-3.5" aria-hidden />
              </button>
            </TooltipTrigger>
            <TooltipContent className="max-w-xs text-xs leading-relaxed">
              {hint}
            </TooltipContent>
          </Tooltip>
        )}
      </span>
    </TableHead>
  );
}

function fmt(v: number | null | undefined, digits: number): string {
  if (v === null || v === undefined) return "—";
  return v.toFixed(digits);
}

function formatActivity(nM: number): string {
  if (nM < 1) return `${nM.toFixed(2)} nM`;
  if (nM < 1000) return `${nM < 10 ? nM.toFixed(1) : Math.round(nM)} nM`;
  return `${(nM / 1000).toFixed(nM < 10_000 ? 1 : 0)} µM`;
}

function sortValue(
  entry: { row: ResultRow; rank: number },
  key: SortKey,
): number | string | null {
  const { row, rank } = entry;
  switch (key) {
    case "rank":
      return rank;
    case "chembl_id":
      return row.compound.chembl_id;
    case "affinity":
      return row.top_pose.gnina_cnn_affinity ?? null;
    case "pose_score":
      return row.top_pose.gnina_cnn_score ?? null;
    case "vina":
      return row.top_pose.vina_affinity_kcal_mol ?? null;
    case "diffdock":
      return row.top_pose.diffdock_confidence ?? null;
    case "activity":
      return row.compound.known_ic50_nm ?? null;
    case "mw":
      return row.compound.mw ?? null;
    case "qed":
      return row.compound.qed ?? null;
  }
}
