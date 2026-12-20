import type { Metadata } from "next";
import { DemoShell } from "@/components/demo/demo-shell";

export const metadata: Metadata = {
  title: "ALFA DISCOVERY",
  description:
    "Read-only and interactive: dereplication, the ADMET gate, Boltz-2 co-folding and the Task-5 QbD optimiser over four preloaded Kazakh plant dossiers.",
};

export default function DiscoveryPage() {
  return <DemoShell />;
}
