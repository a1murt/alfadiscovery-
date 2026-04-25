"use client";

import { useMemo } from "react";
import { cn } from "@/lib/utils";
import type { TargetDetailStructure } from "@/lib/schemas";
import { Badge } from "@/components/ui/badge";

export function StructurePicker({
  structures,
  selectedId,
  onSelect,
}: {
  structures: TargetDetailStructure[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const ordered = useMemo(() => {
    // Co-crystals first, then apo PDBs, AlphaFold last.
    const score = (s: TargetDetailStructure) => {
      if (s.source === "alphafold") return 2;
      if (!s.has_ligand) return 1;
      return 0;
    };
    return [...structures].sort((a, b) => {
      const d = score(a) - score(b);
      if (d !== 0) return d;
      return (a.resolution ?? 99) - (b.resolution ?? 99);
    });
  }, [structures]);

  if (ordered.length === 0) {
    return (
      <div className="rounded-md border bg-muted/30 p-6 text-center text-sm text-muted-foreground">
        No structures available for this target.
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {ordered.map((s) => {
        const isSelected = s.pdb_id === selectedId;
        return (
          <button
            key={s.pdb_id}
            type="button"
            onClick={() => onSelect(s.pdb_id)}
            className={cn(
              "block w-full rounded-md border p-3 text-left transition-colors",
              isSelected
                ? "border-primary bg-primary/5 ring-1 ring-primary"
                : "hover:bg-accent",
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-sm font-semibold">
                {s.pdb_id}
              </span>
              <StructureBadge structure={s} />
            </div>
            <div className="mt-1 text-sm text-muted-foreground">
              {s.label}
            </div>
            <div className="mt-1 flex flex-wrap gap-1.5">
              {s.resolution && (
                <span className="text-xs text-muted-foreground">
                  {s.resolution.toFixed(2)} Å
                </span>
              )}
              {s.ligand_ids.slice(0, 3).map((lig) => (
                <Badge key={lig} variant="outline" className="font-mono text-[10px]">
                  {lig}
                </Badge>
              ))}
            </div>
          </button>
        );
      })}
    </div>
  );
}

function StructureBadge({ structure }: { structure: TargetDetailStructure }) {
  if (structure.source === "alphafold") {
    return <Badge variant="secondary">AlphaFold</Badge>;
  }
  if (structure.has_ligand) {
    return <Badge variant="success">co-crystal</Badge>;
  }
  return <Badge variant="outline">apo</Badge>;
}
