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
}

export function MolstarViewer({
  receptorUrl,
  poseSdfs,
  className,
  visibleRanks,
}: MolstarViewerProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  // Plugin lives in state (not a ref) so the load effect re-runs once init
  // resolves — `useRef` writes don't trigger reactivity, and the receptor /
  // pose-loading effect must wait for the async createPluginUI() to finish
  // before it can call any builders.
  const [plugin, setPlugin] = useState<PluginUIContext | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let createdPlugin: PluginUIContext | null = null;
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
        const p = await createPluginUI({
          target: ref.current,
          spec,
          render: renderReact18,
        });
        if (cancelled) {
          p.dispose();
          return;
        }
        createdPlugin = p;
        setPlugin(p);
      } catch (err) {
        setError((err as Error).message);
      }
    }
    init();
    return () => {
      cancelled = true;
      createdPlugin?.dispose();
      setPlugin(null);
    };
  }, []);

  // (Re)load receptor + poses whenever inputs change.
  useEffect(() => {
    if (!plugin) return;
    let cancelled = false;
    async function load() {
      if (!plugin) return;
      await plugin.clear();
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
  }, [plugin, receptorUrl, poseSdfs, visibleRanks]);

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
