"use client";

/**
 * RU/EN for the expert demo.
 *
 * A typed dictionary rather than an i18n library: there are two locales and one
 * page, so the entire cost of a library here would be bundle size and a build
 * step. The `Dict` type is derived from the English dictionary, which makes a
 * missing Russian key a TypeScript error instead of a silent fallback to English
 * in front of a Russian-speaking audience.
 *
 * Scientific terms that are the same in both languages (SMILES, PAINS, ipTM,
 * pIC50) are deliberately not translated. Inventing a Russian coinage for a
 * field name would make the demo harder to follow for the chemists in the room,
 * who read these as English terms already.
 *
 * Nothing a visitor reads may call this a demo: no such word in either locale,
 * in the page title, in the address or in the texts the API sends. Say what the
 * data is instead (preloaded, synthetic, not computed) - those labels stay.
 */

import { createContext, useCallback, useContext, useMemo, useState } from "react";

export type Locale = "en" | "ru";

const EN = {
  // chrome
  appTitle: "ALFA DISCOVERY",
  appSubtitle: "Zero-Isolation Closed-Loop AI for plant-based drug discovery",
  demoModeBadge: "Read-only, preloaded dossiers",
  language: "Language",

  // tabs
  tab1: "Plant X-Ray",
  tab2: "Safety & ADMET",
  tab3: "3D Co-Folding",
  tab4: "QbD Optimizer",
  tab1Hint: "What is actually new in this extract",
  tab2Hint: "Is it worth any further work",
  tab3Hint: "Does it plausibly bind the target",
  tab4Hint: "How to extract more of it",

  // guided stepper
  guidedDemo: "Guided scenarios",
  step: "Step",
  of: "of",
  next: "Next",
  back: "Back",
  startOver: "Start over",
  runStep: "Run this step",

  // provenance
  provenance: "Provenance",
  source_curated_demo: "Curated preloaded data",
  source_cache: "Pre-computed cache",
  source_live_inference: "Live inference",
  source_unavailable: "No result available",
  computedIn: "computed in",
  pendingPrecompute: "Model precompute has not run in this deployment",

  // tab 1
  selectPlant: "Select a plant dossier",
  chromatogram: "Chromatogram (retention time vs intensity)",
  peakTable: "Peaks",
  rediscoveryRate: "Already known",
  novelPeaks: "Novel",
  peakId: "Peak",
  retentionTime: "RT (min)",
  mz: "m/z",
  intensity: "Intensity",
  adduct: "Adduct",
  formula: "Formula",
  verdict: "Verdict",
  knownAs: "Matches",
  massError: "Mass error",
  verdict_known_rediscovery: "Known (rediscovery)",
  verdict_novel_druglike: "Novel, drug-like",
  verdict_novel_non_druglike: "Novel, not drug-like",
  verdict_ambiguous: "Ambiguous",
  proposedStructure: "Proposed structure",
  proposedStructureWarning:
    "This structure is inferred from the mass shift against a known reference. It has not been isolated or characterised.",
  noStructureClaimed: "No structure claimed - molecular formula only",
  sendToSafety: "Send to Safety gate",
  referenceLibrary: "Reference library",
  massTolerance: "Mass tolerance",

  // tab 2
  structureInput: "Structure (SMILES)",
  runGate: "Run the gate",
  verdictPass: "Pass",
  verdictCaution: "Caution",
  verdictFail: "Fail",
  whyThisVerdict: "Why",
  structuralAlerts: "Structural alerts",
  noAlerts: "No structural alerts matched",
  interferenceAlert: "Assay interference",
  mechanismAlert: "Mechanism (covalent)",
  physicochemical: "Physicochemical profile",
  lipinskiViolations: "Lipinski violations",
  admetEndpoints: "ADMET endpoints",
  endpointName: "Endpoint",
  endpointValue: "Value",
  endpointCategory: "Category",
  notComputed: "Not computed",
  applicabilityDomain: "Applicability domain",
  ood_in_distribution: "In distribution",
  ood_borderline: "Borderline",
  ood_out_of_distribution: "Out of distribution",
  oodWarning:
    "The model is extrapolating. Treat these numbers as a hypothesis, not a measurement.",
  sendToCoFolding: "Send to 3D Co-Folding",

  // tab 3
  selectTarget: "Select a target",
  sequenceMissing: "Sequence not loaded",
  runCoFolding: "Show the complex",
  rerunLive: "Re-run live inference",
  rerunLiveHint:
    "Calls the hosted Boltz-2 endpoint. Tens of seconds, and it consumes the project's free quota.",
  bindingProbability: "Binding probability",
  predictedIc50: "Predicted IC50",
  interfaceConfidence: "Interface confidence (ipTM)",
  structureConfidence: "Structure confidence (pTM)",
  noComplex: "No complex to show",
  noComplexHint:
    "This pair is not in the pre-computed cache and live inference is unavailable. Nothing is being rendered because there is nothing to render.",
  guardrails: "Payload guardrails",
  heavyAtoms: "Heavy atoms",
  targetResidues: "Target residues",
  guardrailRefused: "Refused by the guardrails",
  bindingSite: "Annotated pocket",
  bindingSiteUnverified: "Pocket annotation pending verification",
  lowConfidenceWarning:
    "Below about 0.5 the interface should not be read as a real binding pose.",

  // tab 4
  selectFamily: "Botanical family",
  purityCriterion: "Minimum purity",
  thermalCeiling: "Thermal ceiling",
  priorities: "Priorities",
  weightPurity: "Purity",
  weightYield: "Yield",
  weightBioactivity: "Bioactive content",
  optimize: "Propose next runs",
  observedRuns: "Observed runs",
  paretoFront: "Pareto front",
  proposedRuns: "Proposed runs",
  rank: "#",
  method: "Method",
  temperature: "T (C)",
  time: "Time (min)",
  ethanol: "EtOH",
  pressure: "Pressure (bar)",
  purity: "Purity",
  yield: "Yield",
  bioactive: "Bioactive",
  thermalRisk: "Above the ceiling",
  redZone: "Degradation zone",
  designSpace: "Design space",
  drivers: "What drives the response",
  exportXlsx: "Export to .xlsx",
  exportNotReady: "Export is not wired up yet",
  criterionUnreachable: "Criterion unreachable",
  method_maceration: "Maceration",
  method_ultrasound_assisted: "Ultrasound-assisted",
  method_microwave_assisted: "Microwave-assisted",
  method_supercritical_co2: "Supercritical CO2",
  method_soxhlet: "Soxhlet",

  // errors
  loading: "Loading",
  errorTitle: "Something went wrong",
  retry: "Retry",
} as const;

export type Dict = Record<keyof typeof EN, string>;

const RU: Dict = {
  appTitle: "ALFA DISCOVERY",
  appSubtitle:
    "ИИ замкнутого цикла без изоляции веществ для поиска лекарств из растений",
  demoModeBadge: "Только чтение, предзагруженные досье",
  language: "Язык",

  tab1: "Рентген растения",
  tab2: "Безопасность и ADMET",
  tab3: "3D ко-фолдинг",
  tab4: "QbD-оптимизатор",
  tab1Hint: "Что в этом экстракте действительно новое",
  tab2Hint: "Стоит ли работать дальше",
  tab3Hint: "Связывается ли с мишенью правдоподобно",
  tab4Hint: "Как извлечь больше",

  guidedDemo: "Готовые сценарии",
  step: "Шаг",
  of: "из",
  next: "Дальше",
  back: "Назад",
  startOver: "Сначала",
  runStep: "Выполнить шаг",

  provenance: "Происхождение данных",
  source_curated_demo: "Курируемые предзагруженные данные",
  source_cache: "Предрассчитанный кэш",
  source_live_inference: "Живой инференс",
  source_unavailable: "Результата нет",
  computedIn: "рассчитано за",
  pendingPrecompute: "Предрасчёт моделей в этой установке не выполнялся",

  selectPlant: "Выберите досье растения",
  chromatogram: "Хроматограмма (время удерживания и интенсивность)",
  peakTable: "Пики",
  rediscoveryRate: "Уже известно",
  novelPeaks: "Новое",
  peakId: "Пик",
  retentionTime: "RT (мин)",
  mz: "m/z",
  intensity: "Интенсивность",
  adduct: "Аддукт",
  formula: "Формула",
  verdict: "Вердикт",
  knownAs: "Совпадение",
  massError: "Ошибка массы",
  verdict_known_rediscovery: "Известно (переоткрытие)",
  verdict_novel_druglike: "Новое, лекарствоподобное",
  verdict_novel_non_druglike: "Новое, не лекарствоподобное",
  verdict_ambiguous: "Неоднозначно",
  proposedStructure: "Предполагаемая структура",
  proposedStructureWarning:
    "Структура выведена из сдвига массы относительно известного эталона. Вещество не выделено и не охарактеризовано.",
  noStructureClaimed: "Структура не заявлена - только брутто-формула",
  sendToSafety: "Передать в фильтр безопасности",
  referenceLibrary: "Эталонная библиотека",
  massTolerance: "Допуск по массе",

  structureInput: "Структура (SMILES)",
  runGate: "Запустить фильтр",
  verdictPass: "Проходит",
  verdictCaution: "Осторожно",
  verdictFail: "Не проходит",
  whyThisVerdict: "Почему",
  structuralAlerts: "Структурные алерты",
  noAlerts: "Структурных алертов не найдено",
  interferenceAlert: "Помеха в анализе",
  mechanismAlert: "Механизм (ковалентный)",
  physicochemical: "Физико-химический профиль",
  lipinskiViolations: "Нарушений правила Липински",
  admetEndpoints: "Конечные точки ADMET",
  endpointName: "Показатель",
  endpointValue: "Значение",
  endpointCategory: "Категория",
  notComputed: "Не рассчитано",
  applicabilityDomain: "Область применимости",
  ood_in_distribution: "В распределении",
  ood_borderline: "На границе",
  ood_out_of_distribution: "Вне распределения",
  oodWarning:
    "Модель экстраполирует. Считайте эти числа гипотезой, а не измерением.",
  sendToCoFolding: "Передать в 3D ко-фолдинг",

  selectTarget: "Выберите мишень",
  sequenceMissing: "Последовательность не загружена",
  runCoFolding: "Показать комплекс",
  rerunLive: "Пересчитать вживую",
  rerunLiveHint:
    "Вызывает облачный Boltz-2. Десятки секунд и расход бесплатной квоты проекта.",
  bindingProbability: "Вероятность связывания",
  predictedIc50: "Прогноз IC50",
  interfaceConfidence: "Уверенность по интерфейсу (ipTM)",
  structureConfidence: "Уверенность по структуре (pTM)",
  noComplex: "Комплекса нет",
  noComplexHint:
    "Этой пары нет в предрассчитанном кэше, а живой инференс недоступен. Ничего не отрисовано, потому что отрисовывать нечего.",
  guardrails: "Ограничители запроса",
  heavyAtoms: "Тяжёлых атомов",
  targetResidues: "Остатков в мишени",
  guardrailRefused: "Отклонено ограничителями",
  bindingSite: "Аннотированный карман",
  bindingSiteUnverified: "Аннотация кармана требует проверки",
  lowConfidenceWarning:
    "Ниже примерно 0.5 интерфейс нельзя читать как реальную позу связывания.",

  selectFamily: "Семейство",
  purityCriterion: "Минимальная чистота",
  thermalCeiling: "Температурный потолок",
  priorities: "Приоритеты",
  weightPurity: "Чистота",
  weightYield: "Выход",
  weightBioactivity: "Содержание действующего вещества",
  optimize: "Предложить следующие опыты",
  observedRuns: "Проведённые опыты",
  paretoFront: "Фронт Парето",
  proposedRuns: "Предложенные опыты",
  rank: "№",
  method: "Метод",
  temperature: "T (°C)",
  time: "Время (мин)",
  ethanol: "EtOH",
  pressure: "Давление (бар)",
  purity: "Чистота",
  yield: "Выход",
  bioactive: "Действующее в-во",
  thermalRisk: "Выше потолка",
  redZone: "Зона деградации",
  designSpace: "Пространство проектирования",
  drivers: "Что влияет на отклик",
  exportXlsx: "Выгрузить в .xlsx",
  exportNotReady: "Выгрузка ещё не подключена",
  criterionUnreachable: "Критерий недостижим",
  method_maceration: "Мацерация",
  method_ultrasound_assisted: "Ультразвуковая",
  method_microwave_assisted: "Микроволновая",
  method_supercritical_co2: "Сверхкритический CO2",
  method_soxhlet: "Сокслет",

  loading: "Загрузка",
  errorTitle: "Что-то пошло не так",
  retry: "Повторить",
};

const DICTS: Record<Locale, Dict> = { en: EN, ru: RU };

interface I18nValue {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  t: (key: keyof Dict) => string;
}

const I18nContext = createContext<I18nValue | null>(null);

export function I18nProvider({
  children,
  initialLocale = "ru",
}: {
  children: React.ReactNode;
  initialLocale?: Locale;
}) {
  const [locale, setLocale] = useState<Locale>(initialLocale);
  const t = useCallback((key: keyof Dict) => DICTS[locale][key], [locale]);
  const value = useMemo(() => ({ locale, setLocale, t }), [locale, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const value = useContext(I18nContext);
  if (!value) {
    throw new Error("useI18n must be used inside <I18nProvider>");
  }
  return value;
}
