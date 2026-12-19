"use client";

import { useEffect, useRef, useState } from "react";
import { createPluginUI } from "molstar/lib/mol-plugin-ui/index";
import { renderReact18 } from "molstar/lib/mol-plugin-ui/react18";
import type { PluginUIContext } from "molstar/lib/mol-plugin-ui/context";
import { DefaultPluginUISpec } from "molstar/lib/mol-plugin-ui/spec";
import { Color } from "molstar/lib/mol-util/color";
import "molstar/lib/mol-plugin-ui/skin/light.scss";

// Pose color ramp — top-1 (green) → top-5 (red), one swatch per rank.
const POSE_COLORS = [
  0x16a34a, // emerald-600
  0x2563eb, // blue-600
  0xa855f7, // purple-500
  0xf97316, // orange-500
  0xdc2626, // red-600
];

export interface MolstarViewerProps {
  receptorUrl?: string;
  /** Inline SDF strings (one per pose) ranked from best (index 0). */
  poseSdfs?: string[];
  className?: string;
  /** When set, only the indices in this set are rendered. */
  visibleRanks?: Set<number>;
  /**
   * A single file holding the whole protein-ligand complex, as Boltz-2 returns
   * it. This is a different shape of result from `receptorUrl` + `poseSdfs`,
   * which assume docking: there the protein and the ligand arrive separately and
   * the ligand has several ranked poses. A co-folded complex is one structure
   * with the ligand already inside it, so it needs its own load path and its own
   * format - `receptorUrl` is hard-wired to parse as PDB and would fail here.
   */
  complexUrl?: string;
  /** Format of `complexUrl`; Boltz-2 emits mmCIF. */
  complexFormat?: "mmcif" | "pdb";
}

export function MolstarViewer({
  receptorUrl,
  poseSdfs,
  className,
  visibleRanks,
  complexUrl,
  complexFormat = "mmcif",
}: MolstarViewerProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const pluginRef = useRef<PluginUIContext | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      if (!ref.current) return;
      try {
        const spec = DefaultPluginUISpec();
        spec.layout = {
          initial: {
            isExpanded: false,
            showControls: false,
            controlsDisplay: "reactive",
          },
        };
        spec.config = [
          ...(spec.config ?? []),
        ];
        const plugin = await createPluginUI({
          target: ref.current,
          spec,
          render: renderReact18,
        });
        if (cancelled) {
          plugin.dispose();
          return;
        }
        pluginRef.current = plugin;
      } catch (err) {
        setError((err as Error).message);
      }
    }
    init();
    return () => {
      cancelled = true;
      pluginRef.current?.dispose();
      pluginRef.current = null;
    };
  }, []);

  // (Re)load receptor + poses whenever inputs change.
  useEffect(() => {
    const plugin = pluginRef.current;
    if (!plugin) return;
    let cancelled = false;
    async function load() {
      if (!plugin) return;
      await plugin.clear();
      if (complexUrl) {
        // One download, one trajectory, the default preset. The preset gives the
        // protein a cartoon and the ligand a ball-and-stick automatically,
        // because the ligand is a separate entity inside the same file.
        const data = await plugin.builders.data.download(
          { url: complexUrl, isBinary: false },
          { state: { isGhost: false } },
        );
        const traj = await plugin.builders.structure.parseTrajectory(
          data,
          complexFormat,
        );
        await plugin.builders.structure.hierarchy.applyPreset(traj, "default");
        return;
      }
      if (receptorUrl) {
        const data = await plugin.builders.data.download(
          { url: receptorUrl, isBinary: false },
          { state: { isGhost: false } },
        );
        const traj = await plugin.builders.structure.parseTrajectory(
          data,
          "pdb",
        );
        await plugin.builders.structure.hierarchy.applyPreset(traj, "default");
      }
      if (poseSdfs) {
        for (let i = 0; i < poseSdfs.length; i++) {
          if (cancelled) return;
          if (visibleRanks && !visibleRanks.has(i + 1)) continue;
          const sdf = poseSdfs[i];
          if (!sdf) continue;
          const data = await plugin.builders.data.rawData({
            data: sdf,
            label: `pose-${i + 1}`,
          });
          const traj = await plugin.builders.structure.parseTrajectory(
            data,
            "sdf",
          );
          const model = await plugin.builders.structure.createModel(traj);
          const struct = await plugin.builders.structure.createStructure(model);
          await plugin.builders.structure.representation.addRepresentation(
            struct,
            {
              type: "ball-and-stick",
              color: "uniform",
              colorParams: {
                value: Color(POSE_COLORS[i % POSE_COLORS.length]),
              },
            },
          );
        }
      }
    }
    load().catch((err) => setError((err as Error).message));
    return () => {
      cancelled = true;
    };
  }, [receptorUrl, poseSdfs, visibleRanks, complexUrl, complexFormat]);

  return (
    <div className={className} style={{ position: "relative" }}>
      {error && (
        <div className="absolute inset-0 z-10 flex items-center justify-center bg-background/80 p-4 text-sm text-destructive">
          Mol* error: {error}
        </div>
      )}
      <div ref={ref} className="h-full w-full rounded-md border bg-black/5" />
    </div>
  );
}
