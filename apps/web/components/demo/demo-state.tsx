"use client";

/**
 * The thread that runs through the four tabs.
 *
 * The demo's whole argument is a pipeline - a peak becomes a candidate becomes a
 * complex becomes an extraction plan - so the tabs cannot be four independent
 * screens. This context is the hand-off: clicking "send to the safety gate" on a
 * peak puts its structure here and switches tabs, and Tab 2 opens already
 * holding it.
 *
 * `structureIsProposed` travels with the SMILES on purpose. Once a structure
 * crosses into Tab 2 it looks exactly like a curated reference compound, and the
 * single most damaging thing this demo could do is let a mass-shift hypothesis
 * be read as an identified molecule three screens later. The flag is how the
 * warning follows it.
 */

import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { BotanicalFamily } from "@/lib/demo-schemas";

export type DemoTab = "xray" | "safety" | "cofolding" | "qbd";

export interface CandidateStructure {
  smiles: string;
  /** Peak id, molecule id or free text - whatever the operator should see. */
  label: string;
  /** True when the structure was inferred from a mass shift, not isolated. */
  isProposed: boolean;
  /** Where it came from, so Tab 2 and Tab 3 can say so. */
  originPlantId?: string;
  originPeakId?: string;
}

interface DemoStateValue {
  tab: DemoTab;
  setTab: (tab: DemoTab) => void;

  plantId: string | null;
  setPlantId: (plantId: string | null) => void;

  candidate: CandidateStructure | null;
  /** Put a structure in the safety gate and go there. */
  sendToSafety: (candidate: CandidateStructure) => void;
  /** Keep the structure and go to co-folding. */
  sendToCoFolding: (candidate?: CandidateStructure) => void;

  targetId: string | null;
  setTargetId: (targetId: string | null) => void;

  family: BotanicalFamily;
  setFamily: (family: BotanicalFamily) => void;
}

const DemoStateContext = createContext<DemoStateValue | null>(null);

export function DemoStateProvider({ children }: { children: React.ReactNode }) {
  const [tab, setTab] = useState<DemoTab>("xray");
  const [plantId, setPlantId] = useState<string | null>(null);
  const [candidate, setCandidate] = useState<CandidateStructure | null>(null);
  const [targetId, setTargetId] = useState<string | null>(null);
  const [family, setFamily] = useState<BotanicalFamily>("Euphorbiaceae");

  const sendToSafety = useCallback((next: CandidateStructure) => {
    setCandidate(next);
    setTab("safety");
  }, []);

  const sendToCoFolding = useCallback((next?: CandidateStructure) => {
    if (next) setCandidate(next);
    setTab("cofolding");
  }, []);

  const value = useMemo(
    () => ({
      tab,
      setTab,
      plantId,
      setPlantId,
      candidate,
      sendToSafety,
      sendToCoFolding,
      targetId,
      setTargetId,
      family,
      setFamily,
    }),
    [tab, plantId, candidate, sendToSafety, sendToCoFolding, targetId, family],
  );

  return <DemoStateContext.Provider value={value}>{children}</DemoStateContext.Provider>;
}

export function useDemoState(): DemoStateValue {
  const value = useContext(DemoStateContext);
  if (!value) {
    throw new Error("useDemoState must be used inside <DemoStateProvider>");
  }
  return value;
}
