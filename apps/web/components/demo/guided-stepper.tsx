"use client";

/**
 * The guided demo: the four storylines, each as a short script.
 *
 * WHY A SCRIPT AND NOT A TOUR
 * The person driving this in front of a ministry is a scientist, not a product
 * demonstrator, and the risk is not that they get lost - it is that the
 * interesting beat goes unsaid. Each step therefore carries the *point* of the
 * step in one line, and pressing it sets up the tab and the selection so the
 * operator can talk instead of clicking.
 *
 * The scripts tell the truth about what the audience will see, including where
 * the answer is a refusal. The Thymus story ends with the platform rejecting a
 * compound the literature is full of; the Ferula story ends with a plausible
 * binder being stopped on toxicity. A demo that only shows successes teaches the
 * audience to distrust it the first time something fails in their own hands.
 */

import { Check, PlayCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useDemoState, type DemoTab } from "./demo-state";
import { useI18n } from "@/lib/demo-i18n";
import type { BotanicalFamily } from "@/lib/demo-schemas";
import { cn } from "@/lib/utils";

interface ScriptStep {
  tab: DemoTab;
  en: string;
  ru: string;
  plantId?: string;
  family?: BotanicalFamily;
}

interface Script {
  id: string;
  titleEn: string;
  titleRu: string;
  steps: ScriptStep[];
}

const SCRIPTS: Script[] = [
  {
    id: "golden_hit",
    titleEn: "Artemisia — the golden hit",
    titleRu: "Полынь — золотая находка",
    steps: [
      {
        tab: "xray",
        plantId: "PLT-ARTEMISIA",
        en: "Six of nine peaks are compounds the literature already has. That is the three months the filter saves.",
        ru: "Шесть пиков из девяти — уже известные вещества. Это те три месяца, которые экономит фильтр.",
      },
      {
        tab: "xray",
        plantId: "PLT-ARTEMISIA",
        en: "ART-P07 is +15.9949 Da from a known guaianolide: one oxygen. The structure is a hypothesis, and the screen says so.",
        ru: "ART-P07 отличается от известного гваянолида на +15.9949 Да — один кислород. Структура — гипотеза, и экран это говорит.",
      },
      {
        tab: "safety",
        en: "The gate returns caution, not pass: the α-methylene-γ-lactone is a Michael acceptor. It is also how artemisinin works.",
        ru: "Фильтр даёт «осторожно», а не «проходит»: α-метилен-γ-лактон — акцептор Михаэля. Так же работает и артемизинин.",
      },
      {
        tab: "cofolding",
        en: "Co-fold it into STAT3 — the classic sesquiterpene-lactone target. Read the affinity next to the interface confidence.",
        ru: "Свернуть с STAT3 — классической мишенью сесквитерпеновых лактонов. Аффинность читать рядом с уверенностью по интерфейсу.",
      },
    ],
  },
  {
    id: "pains_trap",
    titleEn: "Thymus — the false-positive trap",
    titleRu: "Чабрец — ловушка ложного срабатывания",
    steps: [
      {
        tab: "xray",
        plantId: "PLT-THYMUS",
        en: "Rosmarinic acid dominates the extract and looks active in almost every assay ever run on it.",
        ru: "Розмариновая кислота доминирует в экстракте и выглядит активной почти в любом анализе.",
      },
      {
        tab: "safety",
        en: "The gate fails it: the catechol is an assay-interference motif. The activity is the assay, not the molecule.",
        ru: "Фильтр её отклоняет: катехол — мотив помехи в анализе. Активность даёт анализ, а не молекула.",
      },
    ],
  },
  {
    id: "toxicity_guard",
    titleEn: "Ferula — toxicity and the uncertainty guard",
    titleRu: "Ферула — токсичность и защита от неопределённости",
    steps: [
      {
        tab: "xray",
        plantId: "PLT-FERULA",
        en: "FER-P01 is a hydroxylated ferulenol: a prenylated coumarin, drug-like by the numbers.",
        ru: "FER-P01 — гидроксилированный феруленол: пренилированный кумарин, по числам лекарствоподобный.",
      },
      {
        tab: "safety",
        en: "Ferulenol is the anticoagulant in spoiled giant fennel. The out-of-distribution badge says the model is extrapolating too.",
        ru: "Феруленол — антикоагулянт из испорченной ферулы. Бейдж «вне распределения» говорит, что модель ещё и экстраполирует.",
      },
      {
        tab: "cofolding",
        en: "It may well bind. Binding was never the question that stops a programme — safety is.",
        ru: "Связываться он может. Но программу останавливает не связывание, а безопасность.",
      },
    ],
  },
  {
    id: "qbd_link",
    titleEn: "Euphorbia — the Task 5 link",
    titleRu: "Молочай — связка с Задачей 5",
    steps: [
      {
        tab: "xray",
        plantId: "PLT-EUPHORBIA",
        en: "EUP-P01 has a formula and no structure. We do not draw one, so it cannot be co-folded — and the tool says why.",
        ru: "У EUP-P01 есть формула и нет структуры. Мы её не рисуем, поэтому ко-фолдинг невозможен — и инструмент объясняет почему.",
      },
      {
        tab: "qbd",
        family: "Euphorbiaceae",
        en: "Ingenane diterpenes degrade above 70 °C, so Soxhlet is out of the design space before the optimiser starts.",
        ru: "Ингенановые дитерпены разрушаются выше 70 °C, поэтому Сокслет выпадает из пространства ещё до старта оптимизатора.",
      },
      {
        tab: "qbd",
        family: "Euphorbiaceae",
        en: "Purity and yield pull against each other. The proposals sit on the frontier; the dashed line is the specification they are held to.",
        ru: "Чистота и выход тянут в разные стороны. Предложения лежат на фронте; пунктир — спецификация, под которую их держат.",
      },
    ],
  },
];

export function GuidedStepper({
  activeScriptId,
  activeStep,
  onChange,
}: {
  activeScriptId: string | null;
  activeStep: number;
  onChange: (scriptId: string | null, step: number) => void;
}) {
  const { t, locale } = useI18n();
  const { setTab, setPlantId, setFamily } = useDemoState();

  const script = SCRIPTS.find((entry) => entry.id === activeScriptId) ?? null;

  function apply(target: Script, stepIndex: number) {
    const step = target.steps[stepIndex];
    if (!step) return;
    if (step.plantId) setPlantId(step.plantId);
    if (step.family) setFamily(step.family);
    setTab(step.tab);
    onChange(target.id, stepIndex);
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <PlayCircle className="h-4 w-4" aria-hidden />
          {t("guidedDemo")}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap gap-1.5">
          {SCRIPTS.map((entry) => (
            <button
              key={entry.id}
              type="button"
              aria-pressed={entry.id === activeScriptId}
              onClick={() => apply(entry, 0)}
              className={cn(
                "rounded-md border px-2.5 py-1 text-sm transition-colors",
                entry.id === activeScriptId
                  ? "border-primary bg-accent"
                  : "hover:bg-accent/50",
              )}
            >
              {locale === "ru" ? entry.titleRu : entry.titleEn}
            </button>
          ))}
          {activeScriptId && (
            <Button size="sm" variant="ghost" onClick={() => onChange(null, 0)}>
              {t("startOver")}
            </Button>
          )}
        </div>

        {script && (
          <div className="space-y-3">
            <ol className="space-y-1.5">
              {script.steps.map((step, index) => (
                <li key={index}>
                  <button
                    type="button"
                    onClick={() => apply(script, index)}
                    className={cn(
                      "flex w-full gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors",
                      index === activeStep ? "bg-accent" : "hover:bg-accent/50",
                    )}
                  >
                    <span
                      aria-hidden
                      className={cn(
                        "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold",
                        index < activeStep
                          ? "bg-primary text-primary-foreground"
                          : index === activeStep
                            ? "border-2 border-primary"
                            : "border border-muted-foreground/40",
                      )}
                    >
                      {index < activeStep ? <Check className="h-2.5 w-2.5" /> : null}
                    </span>
                    <span
                      className={cn(
                        index === activeStep ? "text-foreground" : "text-muted-foreground",
                      )}
                    >
                      {locale === "ru" ? step.ru : step.en}
                    </span>
                  </button>
                </li>
              ))}
            </ol>

            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={activeStep === 0}
                onClick={() => apply(script, activeStep - 1)}
              >
                {t("back")}
              </Button>
              <Button
                size="sm"
                disabled={activeStep >= script.steps.length - 1}
                onClick={() => apply(script, activeStep + 1)}
              >
                {t("next")}
              </Button>
              <span className="text-xs tabular-nums text-muted-foreground">
                {t("step")} {activeStep + 1} {t("of")} {script.steps.length}
              </span>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
