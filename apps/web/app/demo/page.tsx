import type { Metadata } from "next";
import { DemoShell } from "@/components/demo/demo-shell";

export const metadata: Metadata = {
  title: "ALFA DISCOVERY — expert demo",
  description:
    "Read-only interactive demo: dereplication, the ADMET gate, Boltz-2 co-folding and the Task-5 QbD optimiser over four preloaded Kazakh plant dossiers.",
};

export default function DemoPage() {
  return <DemoShell />;
}
