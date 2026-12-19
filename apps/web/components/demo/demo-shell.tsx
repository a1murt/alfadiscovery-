"use client";

/**
 * The expert demo shell: four tabs, the guided script, and the language toggle.
 *
 * The "read-only, preloaded dossiers" badge in the header is not modesty - it is
 * the scope of v1, stated where nobody can miss it. There is no upload path in
 * this build, by design, and a visitor who assumes otherwise will ask the wrong
 * question about data governance.
 */

import { useState } from "react";
import { Languages, Microscope, Shield, Boxes, SlidersHorizontal } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DemoStateProvider, useDemoState, type DemoTab } from "./demo-state";
import { GuidedStepper } from "./guided-stepper";
import { TabCoFolding } from "./tab-cofolding";
import { TabPlantXRay } from "./tab-plant-xray";
import { TabQbD } from "./tab-qbd";
import { TabSafetyGate } from "./tab-safety-gate";
import { I18nProvider, useI18n, type Dict } from "@/lib/demo-i18n";

const TABS: {
  value: DemoTab;
  labelKey: keyof Dict;
  hintKey: keyof Dict;
  icon: typeof Microscope;
}[] = [
  { value: "xray", labelKey: "tab1", hintKey: "tab1Hint", icon: Microscope },
  { value: "safety", labelKey: "tab2", hintKey: "tab2Hint", icon: Shield },
  { value: "cofolding", labelKey: "tab3", hintKey: "tab3Hint", icon: Boxes },
  { value: "qbd", labelKey: "tab4", hintKey: "tab4Hint", icon: SlidersHorizontal },
];

export function DemoShell() {
  return (
    <I18nProvider initialLocale="ru">
      <DemoStateProvider>
        <DemoBody />
      </DemoStateProvider>
    </I18nProvider>
  );
}

function DemoBody() {
  const { t, locale, setLocale } = useI18n();
  const { tab, setTab } = useDemoState();
  const [script, setScript] = useState<{ id: string | null; step: number }>({
    id: null,
    step: 0,
  });

  return (
    <div className="mx-auto w-full max-w-7xl space-y-5 px-4 py-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{t("appTitle")}</h1>
          <p className="text-sm text-muted-foreground">{t("appSubtitle")}</p>
          <Badge variant="secondary" className="mt-2 font-normal">
            {t("demoModeBadge")}
          </Badge>
        </div>

        <div className="flex items-center gap-1" role="group" aria-label={t("language")}>
          <Languages className="mr-1 h-4 w-4 text-muted-foreground" aria-hidden />
          {(["ru", "en"] as const).map((entry) => (
            <Button
              key={entry}
              size="sm"
              variant={locale === entry ? "default" : "ghost"}
              onClick={() => setLocale(entry)}
              aria-pressed={locale === entry}
            >
              {entry.toUpperCase()}
            </Button>
          ))}
        </div>
      </header>

      <GuidedStepper
        activeScriptId={script.id}
        activeStep={script.step}
        onChange={(id, step) => setScript({ id, step })}
      />

      <Tabs value={tab} onValueChange={(value) => setTab(value as DemoTab)}>
        <TabsList className="h-auto flex-wrap">
          {TABS.map(({ value, labelKey, hintKey, icon: Icon }) => (
            <TabsTrigger key={value} value={value} className="flex-col items-start gap-0.5 py-2">
              <span className="inline-flex items-center gap-1.5 font-medium">
                <Icon className="h-3.5 w-3.5" aria-hidden />
                {t(labelKey)}
              </span>
              <span className="text-xs font-normal text-muted-foreground">{t(hintKey)}</span>
            </TabsTrigger>
          ))}
        </TabsList>

        <TabsContent value="xray">
          <TabPlantXRay />
        </TabsContent>
        <TabsContent value="safety">
          <TabSafetyGate />
        </TabsContent>
        <TabsContent value="cofolding">
          <TabCoFolding />
        </TabsContent>
        <TabsContent value="qbd">
          <TabQbD />
        </TabsContent>
      </Tabs>
    </div>
  );
}
