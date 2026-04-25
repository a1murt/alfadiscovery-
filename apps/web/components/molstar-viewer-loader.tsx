"use client";

import dynamic from "next/dynamic";
import { Skeleton } from "@/components/ui/skeleton";

// Mol* drags in DOM-only modules and large WASM — we hard-disable SSR.
export const MolstarViewer = dynamic(
  () => import("./molstar-viewer").then((m) => m.MolstarViewer),
  {
    ssr: false,
    loading: () => <Skeleton className="h-full w-full" />,
  },
);
