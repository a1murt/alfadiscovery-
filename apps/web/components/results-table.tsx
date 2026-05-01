"use client";

import { useMemo, useState } from "react";
import { ArrowUpDown, ExternalLink, Filter } from "lucide-react";
import { Button } from "@/components/ui/button";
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
  | "mw"
  | "qed"
  | "diffdock"
  | "gnina"
  | "ic50";

const ASC = 1;
const DESC = -1;

interface SortState {
  key: SortKey;
  direction: 1 | -1;
}

export function ResultsTable({ rows }: { rows: ResultRow[] }) {
  const [sort, setSort] = useState<SortState>({ key: "rank", direction: ASC });
  const [drugLikeOnly, setDrugLikeOnly] = useState(false);

  const indexed = useMemo(
    () => rows.map((row, i) => ({ row, originalRank: i + 1 })),
    [rows],
  );

  const filtered = useMemo(() => {
    if (!drugLikeOnly) return indexed;
    return indexed.filter(
      ({ row }) =>
        row.compound.lipinski_pass !== false &&
        (row.compound.qed === null || row.compound.qed === undefined || row.compound.qed >= 0.4),
    );
  }, [indexed, drugLikeOnly]);

  const sorted = useMemo(() => {
    const out = [...filtered];
    out.sort((a, b) => {
      const valueA = pickSortValue(a, sort.key);
      const valueB = pickSortValue(b, sort.key);
      if (valueA === valueB) return 0;
      if (valueA === null) return 1;
      if (valueB === null) return -1;
      return valueA < valueB ? -sort.direction : sort.direction;
    });
    return out;
  }, [filtered, sort]);

  function toggleSort(key: SortKey) {
    setSort((prev) =>
      prev.key === key
        ? { key, direction: (prev.direction * -1) as 1 | -1 }
        : { key, direction: ASC },
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <Button
          variant={drugLikeOnly ? "default" : "outline"}
          size="sm"
          onClick={() => setDrugLikeOnly((v) => !v)}
          className="gap-2"
        >
          <Filter className="h-3.5 w-3.5" />
          Drug-like only (Ro5 + QED ≥ 0.4)
        </Button>
        <div className="text-xs text-muted-foreground">
          {sorted.length} compound{sorted.length === 1 ? "" : "s"}
        </div>
      </div>
      <TooltipProvider delayDuration={200}>
        <div className="rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <SortableHead
                  label="Rank"
                  active={sort.key === "rank"}
                  direction={sort.direction}
                  onClick={() => toggleSort("rank")}
                />
                <SortableHead
                  label="ChEMBL"
                  active={sort.key === "chembl_id"}
                  direction={sort.direction}
                  onClick={() => toggleSort("chembl_id")}
                />
                <TableHead>SMILES</TableHead>
                <SortableHead
                  label="MW"
                  active={sort.key === "mw"}
                  direction={sort.direction}
                  onClick={() => toggleSort("mw")}
                  align="right"
                />
                <SortableHead
                  label="QED"
                  active={sort.key === "qed"}
                  direction={sort.direction}
                  onClick={() => toggleSort("qed")}
                  align="right"
                />
                <SortableHead
                  label="DiffDock"
                  active={sort.key === "diffdock"}
                  direction={sort.direction}
                  onClick={() => toggleSort("diffdock")}
                  align="right"
                />
                <SortableHead
                  label="GNINA pKd"
                  active={sort.key === "gnina"}
                  direction={sort.direction}
                  onClick={() => toggleSort("gnina")}
                  align="right"
                />
                <SortableHead
                  label="IC50 (nM)"
                  active={sort.key === "ic50"}
                  direction={sort.direction}
                  onClick={() => toggleSort("ic50")}
                  align="right"
                />
                <TableHead>ADMET</TableHead>
                <TableHead>Links</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sorted.map(({ row, originalRank }) => (
                <TableRow key={row.compound.chembl_id}>
                  <TableCell className="font-mono">{originalRank}</TableCell>
                  <TableCell className="font-mono text-xs">
                    {row.compound.chembl_id}
                  </TableCell>
                  <TableCell>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <span className="block max-w-[16rem] cursor-help truncate font-mono text-xs">
                          {row.compound.canonical_smiles}
                        </span>
                      </TooltipTrigger>
                      <TooltipContent className="max-w-md break-all">
                        {row.compound.canonical_smiles}
                      </TooltipContent>
                    </Tooltip>
                    {row.compound.pains_flags.length > 0 && (
                      <Badge variant="warning" className="mt-1">
                        PAINS
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {fmt(row.compound.mw, 1)}
                  </TableCell>
                  <TableCell
                    className={cn(
                      "text-right tabular-nums",
                      row.compound.qed !== null &&
                        row.compound.qed !== undefined &&
                        row.compound.qed < 0.4 &&
                        "text-amber-700 dark:text-amber-400",
                    )}
                  >
                    {fmt(row.compound.qed, 2)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {fmt(row.top_pose.diffdock_confidence, 2)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums font-medium">
                    {fmt(row.top_pose.gnina_cnn_affinity, 2)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {fmt(row.compound.known_ic50_nm, 1)}
                  </TableCell>
                  <TableCell>
                    <AdmetBadge validation={row.compound.validation} />
                  </TableCell>
                  <TableCell>
                    <a
                      href={`https://www.ebi.ac.uk/chembl/compound_report_card/${row.compound.chembl_id}`}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                    >
                      ChEMBL <ExternalLink className="h-3 w-3" />
                    </a>
                  </TableCell>
                </TableRow>
              ))}
              {sorted.length === 0 && (
                <TableRow>
                  <TableCell
                    colSpan={10}
                    className="text-center text-sm text-muted-foreground"
                  >
                    No compounds match the active filters.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
      </TooltipProvider>
    </div>
  );
}

function SortableHead({
  label,
  active,
  direction,
  onClick,
  align = "left",
}: {
  label: string;
  active: boolean;
  direction: 1 | -1;
  onClick: () => void;
  align?: "left" | "right";
}) {
  return (
    <TableHead className={cn(align === "right" && "text-right")}>
      <button
        type="button"
        onClick={onClick}
        className={cn(
          "inline-flex items-center gap-1 hover:text-foreground",
          active && "text-foreground",
        )}
      >
        {label}
        <ArrowUpDown
          className={cn(
            "h-3 w-3 opacity-50",
            active && "opacity-100",
            active && direction === DESC && "rotate-180",
          )}
        />
      </button>
    </TableHead>
  );
}

function fmt(v: number | null | undefined, digits: number): string {
  if (v === null || v === undefined) return "—";
  return v.toFixed(digits);
}

function pickSortValue(
  entry: { row: ResultRow; originalRank: number },
  key: SortKey,
): number | string | null {
  const { row, originalRank } = entry;
  switch (key) {
    case "rank":
      return originalRank;
    case "chembl_id":
      return row.compound.chembl_id;
    case "mw":
      return row.compound.mw ?? null;
    case "qed":
      return row.compound.qed ?? null;
    case "diffdock":
      return row.top_pose.diffdock_confidence ?? null;
    case "gnina":
      return row.top_pose.gnina_cnn_affinity ?? null;
    case "ic50":
      return row.compound.known_ic50_nm ?? null;
  }
}
