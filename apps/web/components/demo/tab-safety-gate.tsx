"use client";

/**
 * Tab 2 - the safety gate. PAINS, Brenk, NIH, physicochemistry, ADMET.
 *
 * THE DISTINCTION THIS SCREEN EXISTS TO MAKE
 * A naive alert filter rejects artemisinin. Its endoperoxide bridge trips
 * `BRENK:peroxide`, and that bridge is the pharmacophore - the reason the drug
 * works, worth a Nobel Prize. A filter that cannot tell an assay-interference
 * motif (a catechol that quenches the readout) from a mechanism motif (a warhead
 * that is the mechanism) throws away the find and keeps the noise.
 *
 * So this screen never shows a bare alert list. Every alert is labelled with
 * which kind it is, and the verdict text says which alerts drove it. The backend
 * decides; the UI's job is to make the reasoning legible rather than to restate
 * a red badge.
 *
 * ENDPOINTS THAT ARE NULL STAY BLANK
 * An endpoint the precompute has not produced renders as "not computed", never
 * as 0. A zero probability of liver injury is a claim about a molecule; a blank
 * is a statement about this deployment.
 */

import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { ArrowRight, ShieldAlert, ShieldCheck, ShieldX } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useDemoState } from "./demo-state";
import { HonestyWarning, ProvenanceStrip } from "./provenance";
import { demoApi } from "@/lib/demo-api";
import { useI18n, type Dict } from "@/lib/demo-i18n";
import type { AdmetResponse, AdmetVerdict, OodStatus, StructuralAlert } from "@/lib/demo-schemas";
import { cn } from "@/lib/utils";

/**
 * Which catalogues describe assay interference and which describe a mechanism.
 *
 * PAINS is interference by construction - the whole catalogue is "this compound
 * breaks the assay". Brenk and NIH mix the two: a catechol is interference, a
 * peroxide or a Michael acceptor is a warhead. The names below are the
 * mechanism-side ones, and they mirror ALERT_CONTEXT in
 * apps/api/app/services/demo/admet.py. The server's classification is
 * authoritative for the verdict; this map only chooses a word for the badge.
 */
const MECHANISM_ALERTS = new Set([
  "peroxide",
  "Michael_acceptor_1",
  "acrylate",
  "halo_acrylate",
  "isolated_alkene",
]);

const VERDICT_STYLE: Record<
  AdmetVerdict,
  { icon: typeof ShieldCheck; color: string; labelKey: keyof Dict }
> = {
  pass: { icon: ShieldCheck, color: "var(--viz-status-good)", labelKey: "verdictPass" },
  caution: { icon: ShieldAlert, color: "var(--viz-status-warning)", labelKey: "verdictCaution" },
  fail: { icon: ShieldX, color: "var(--viz-status-critical)", labelKey: "verdictFail" },
};

const OOD_STYLE: Record<OodStatus, { color: string; labelKey: keyof Dict }> = {
  in_distribution: { color: "var(--viz-status-good)", labelKey: "ood_in_distribution" },
  borderline: { color: "var(--viz-status-warning)", labelKey: "ood_borderline" },
  out_of_distribution: {
    color: "var(--viz-status-critical)",
    labelKey: "ood_out_of_distribution",
  },
};

export function TabSafetyGate() {
  const { t } = useI18n();
  const { candidate, sendToCoFolding } = useDemoState();
  const [smiles, setSmiles] = useState("");

  const gate = useMutation({
    mutationFn: (input: string) => demoApi.checkAdmet({ smiles: input }),
  });

  // A structure handed over from Tab 1 runs on arrival: the operator clicked
  // "send to the safety gate", which is already the instruction to run it.
  useEffect(() => {
    if (candidate) {
      setSmiles(candidate.smiles);
      gate.mutate(candidate.smiles);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [candidate?.smiles]);

  return (
    <div className="space-y-5">
      <form
        className="flex flex-col gap-2 sm:flex-row sm:items-end"
        onSubmit={(event) => {
          event.preventDefault();
          if (smiles.trim()) gate.mutate(smiles.trim());
        }}
      >
        <div className="flex-1 space-y-1.5">
          <Label htmlFor="smiles">{t("structureInput")}</Label>
          <Input
            id="smiles"
            value={smiles}
            onChange={(event) => setSmiles(event.target.value)}
            placeholder="CC1CCC2C(C)C(=O)OC3OC4(C)CCC1C32OO4"
            spellCheck={false}
            className="font-mono text-sm"
          />
        </div>
        <Button type="submit" disabled={!smiles.trim() || gate.isPending}>
          {gate.isPending ? t("loading") : t("runGate")}
        </Button>
      </form>

      {candidate?.isProposed && (
        <HonestyWarning
          title={`${t("proposedStructure")} — ${candidate.label}`}
          body={t("proposedStructureWarning")}
        />
      )}

      {gate.isPending && <Skeleton className="h-64" />}

      {gate.isError && (
        <HonestyWarning
          tone="critical"
          title={t("errorTitle")}
          body={(gate.error as Error).message}
        />
      )}

      {gate.data && (
        <GateResult
          result={gate.data}
          onSendToCoFolding={() =>
            sendToCoFolding({
              smiles: gate.data.canonical_smiles,
              label: candidate?.label ?? gate.data.name ?? gate.data.canonical_smiles,
              isProposed: candidate?.isProposed ?? false,
              originPlantId: candidate?.originPlantId,
              originPeakId: candidate?.originPeakId,
            })
          }
        />
      )}
    </div>
  );
}

function GateResult({
  result,
  onSendToCoFolding,
}: {
  result: AdmetResponse;
  onSendToCoFolding: () => void;
}) {
  const { t } = useI18n();
  const style = VERDICT_STYLE[result.verdict];
  const Icon = style.icon;
  const ood = OOD_STYLE[result.ood.status];

  return (
    <div className="space-y-5">
      <Card>
        <CardContent className="flex flex-wrap items-start justify-between gap-4 pt-6">
          <div className="flex items-start gap-3">
            <Icon className="mt-0.5 h-6 w-6 shrink-0" style={{ color: style.color }} aria-hidden />
            <div>
              {/* Icon plus word: a status is never colour alone. */}
              <p className="text-lg font-semibold" style={{ color: style.color }}>
                {t(style.labelKey)}
              </p>
              {result.name && (
                <p className="text-sm text-muted-foreground">
                  {result.name}
                  {result.molecule_id && (
                    <span className="ml-1.5 font-mono text-xs">{result.molecule_id}</span>
                  )}
                </p>
              )}
            </div>
          </div>

          {result.boltz_eligible && (
            <Button variant="outline" onClick={onSendToCoFolding}>
              {t("sendToCoFolding")}
              <ArrowRight className="ml-1 h-4 w-4" aria-hidden />
            </Button>
          )}
        </CardContent>
      </Card>

      {result.verdict_reasons.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t("whyThisVerdict")}</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-1.5 text-sm text-muted-foreground">
              {result.verdict_reasons.map((reason, index) => (
                <li key={index} className="flex gap-2">
                  <span aria-hidden className="select-none">
                    ·
                  </span>
                  <span>{reason}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t("structuralAlerts")}</CardTitle>
          </CardHeader>
          <CardContent>
            {result.structural_alerts.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("noAlerts")}</p>
            ) : (
              <ul className="space-y-2">
                {result.structural_alerts.map((alert, index) => (
                  <AlertRow key={index} alert={alert} />
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t("physicochemical")}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1.5 text-sm">
            <PhysChemRow label="MW" value={`${result.physchem.molecular_weight.toFixed(2)} Da`} />
            <PhysChemRow label={t("formula")} value={result.physchem.molecular_formula} />
            <PhysChemRow label="logP" value={result.physchem.logp.toFixed(2)} />
            <PhysChemRow label="TPSA" value={`${result.physchem.tpsa.toFixed(1)} Å²`} />
            <PhysChemRow label="QED" value={result.physchem.qed.toFixed(3)} />
            <PhysChemRow label={t("heavyAtoms")} value={String(result.physchem.heavy_atoms)} />
            <PhysChemRow
              label={t("lipinskiViolations")}
              value={String(result.physchem.lipinski_violations)}
              emphasis={result.physchem.lipinski_violations > 1}
            />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2 text-base">
            {t("applicabilityDomain")}
            <Badge
              variant="outline"
              className="font-normal"
              style={{ color: ood.color, borderColor: ood.color }}
            >
              {t(ood.labelKey)}
            </Badge>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          <p className="text-sm text-muted-foreground">{result.ood.explanation}</p>
          <p className="text-xs text-muted-foreground">
            Tanimoto {result.ood.max_tanimoto_similarity.toFixed(3)} · {result.ood.training_set}
          </p>
          {result.ood.status === "out_of_distribution" && (
            <HonestyWarning title={t("ood_out_of_distribution")} body={t("oodWarning")} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">
            {t("admetEndpoints")}
            <span className="ml-2 text-sm font-normal text-muted-foreground">
              {result.endpoint_count}
            </span>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {result.endpoints.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("notComputed")}</p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("endpointName")}</TableHead>
                    <TableHead className="text-right">{t("endpointValue")}</TableHead>
                    <TableHead>{t("endpointCategory")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {result.endpoints.map((endpoint) => (
                    <TableRow key={endpoint.name}>
                      <TableCell>{endpoint.name}</TableCell>
                      <TableCell className="text-right tabular-nums">
                        {endpoint.value === null ? (
                          <span className="text-muted-foreground">{t("notComputed")}</span>
                        ) : endpoint.is_probability ? (
                          `${(endpoint.value * 100).toFixed(0)}%`
                        ) : (
                          `${endpoint.value.toFixed(2)}${endpoint.unit ? ` ${endpoint.unit}` : ""}`
                        )}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {endpoint.category}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>

      <ProvenanceStrip meta={result.meta} />
    </div>
  );
}

function AlertRow({ alert }: { alert: StructuralAlert }) {
  const { t } = useI18n();
  const isMechanism = MECHANISM_ALERTS.has(alert.alert_name);

  return (
    <li className="rounded-md border px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <code className="text-xs">
          {alert.catalog}:{alert.alert_name}
        </code>
        <Badge
          variant="outline"
          className="font-normal"
          style={{
            color: isMechanism ? "var(--viz-status-warning)" : "var(--viz-status-critical)",
            borderColor: isMechanism
              ? "var(--viz-status-warning)"
              : "var(--viz-status-critical)",
          }}
        >
          {isMechanism ? t("mechanismAlert") : t("interferenceAlert")}
        </Badge>
        <span className="ml-auto text-xs text-muted-foreground">
          {alert.matched_atom_indices.length} atoms
        </span>
      </div>
      {alert.description && (
        <p className="mt-1 text-xs text-muted-foreground">{alert.description}</p>
      )}
    </li>
  );
}

function PhysChemRow({
  label,
  value,
  emphasis,
}: {
  label: string;
  value: string;
  emphasis?: boolean;
}) {
  return (
    <div className="flex justify-between gap-4">
      <span className="text-muted-foreground">{label}</span>
      <span
        className={cn("tabular-nums", emphasis && "font-semibold")}
        style={emphasis ? { color: "var(--viz-status-warning)" } : undefined}
      >
        {value}
      </span>
    </div>
  );
}
