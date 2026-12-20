/**
 * TypeScript mirrors of the demo contracts in apps/api/app/schemas/demo.py.
 *
 * WHY THESE ARE STRICT
 * Every closed set below is a `z.enum`, not a `z.string()`. The frontend and the
 * backend ship from one repository, so a value the UI has never heard of is a
 * build-time mistake, and a parse failure says so in one line. A permissive
 * `z.string()` would instead render an unknown verdict as an empty badge - the
 * demo would look fine and mean nothing, which is the failure mode this whole
 * system is designed to make impossible.
 *
 * WHAT MUST NEVER BE OPTIONAL-WITH-A-DEFAULT
 * Numeric predictions are `.nullable()`, never defaulted to 0. Null means "not
 * computed"; zero is a scientific claim. Collapsing the two in a schema is how a
 * blank cell turns into "hERG risk: 0%".
 */

import { z } from "zod";

// --- provenance -------------------------------------------------------------

export const dataSourceSchema = z.enum([
  "curated_demo",
  "cache",
  "live_inference",
  /** No result at all: nothing cached, nothing computed. */
  "unavailable",
]);

export const computeBackendSchema = z.enum([
  "rdkit_cpu",
  "rsm_numpy",
  "svc_metabolomics",
  "svc_admet",
  "svc_qbd",
  "nim_cloud",
  "local_boltz2",
  "fixture",
]);

export const demoMetaSchema = z.object({
  data_source: dataSourceSchema,
  backend: computeBackendSchema,
  runtime_ms: z.number().int(),
  cache_key: z.string().nullable(),
  pending_precompute: z.boolean(),
  computed_at: z.string().nullable(),
  notes: z.array(z.string()),
});

export type DemoMeta = z.infer<typeof demoMetaSchema>;

// --- taxonomy and storylines ------------------------------------------------

export const botanicalFamilySchema = z.enum([
  "Asteraceae",
  "Lamiaceae",
  "Euphorbiaceae",
  "Apiaceae",
]);

export const demoStorylineSchema = z.enum([
  "golden_hit",
  "pains_trap",
  "toxicity_guard",
  "qbd_link",
]);

export type BotanicalFamily = z.infer<typeof botanicalFamilySchema>;
export type DemoStoryline = z.infer<typeof demoStorylineSchema>;

// --- Tab 1: metabolomics ----------------------------------------------------

export const peakVerdictSchema = z.enum([
  "known_rediscovery",
  "novel_druglike",
  "novel_non_druglike",
  "ambiguous",
]);

export type PeakVerdict = z.infer<typeof peakVerdictSchema>;

export const dereplicationMatchSchema = z.object({
  reference_id: z.string(),
  name: z.string(),
  smiles: z.string().nullable(),
  molecular_formula: z.string(),
  exact_mass: z.number(),
  mass_error_ppm: z.number(),
  spectral_cosine: z.number().nullable(),
  reported_in_genus: z.boolean(),
});

export const spectralPeakSchema = z.object({
  peak_id: z.string(),
  mz: z.number(),
  retention_time_min: z.number(),
  intensity: z.number(),
  adduct: z.string(),
  putative_formula: z.string().nullable(),
  verdict: peakVerdictSchema,
  verdict_basis: z.string(),
  dereplication: dereplicationMatchSchema.nullable(),
  candidate_smiles: z.string().nullable(),
  /** True when the structure is inferred from a mass shift, not isolated. */
  structure_is_proposed: z.boolean(),
  compound_class: z.string().nullable(),
  drug_likeness_qed: z.number().nullable(),
  dreams_neighbors: z.array(z.string()),
  novelty_score: z.number(),
});

export type SpectralPeak = z.infer<typeof spectralPeakSchema>;

export const metabolomicsCountsSchema = z.object({
  total: z.number().int(),
  known_rediscovery: z.number().int(),
  novel_druglike: z.number().int(),
  novel_non_druglike: z.number().int(),
  ambiguous: z.number().int(),
  rediscovery_rate: z.number(),
});

export const plantSummarySchema = z.object({
  plant_id: z.string(),
  scientific_name: z.string(),
  common_name_ru: z.string().nullable(),
  common_name_kk: z.string().nullable(),
  family: botanicalFamilySchema,
  storyline: demoStorylineSchema,
  storyline_headline_en: z.string(),
  storyline_headline_ru: z.string(),
  collection_site: z.string().nullable(),
  peak_count: z.number().int(),
  novel_peak_count: z.number().int(),
});

export type PlantSummary = z.infer<typeof plantSummarySchema>;

export const plantListResponseSchema = z.object({
  request_id: z.string(),
  plants: z.array(plantSummarySchema),
  meta: demoMetaSchema,
});

export const plantDossierSchema = z.object({
  summary: plantSummarySchema,
  plant_part: z.string(),
  extraction_solvent: z.string(),
  lcms_method: z.string(),
  instrument: z.string(),
  spectra_file: z.string().nullable(),
  curation_note: z.string(),
});

export const plantDossierResponseSchema = z.object({
  request_id: z.string(),
  dossier: plantDossierSchema,
  meta: demoMetaSchema,
});

export const metabolomicsResponseSchema = z.object({
  request_id: z.string(),
  plant_id: z.string(),
  scientific_name: z.string(),
  family: botanicalFamilySchema,
  storyline: demoStorylineSchema,
  peaks: z.array(spectralPeakSchema),
  counts: metabolomicsCountsSchema,
  reference_library: z.string(),
  mass_tolerance_ppm: z.number(),
  meta: demoMetaSchema,
});

export type MetabolomicsResponse = z.infer<typeof metabolomicsResponseSchema>;

// --- Tab 2: safety and ADMET ------------------------------------------------

export const alertSeveritySchema = z.enum(["info", "warning", "critical"]);
export const admetCategorySchema = z.enum([
  "absorption",
  "distribution",
  "metabolism",
  "excretion",
  "toxicity",
  "physchem",
]);
export const interpretationSchema = z.enum([
  "favorable",
  "caution",
  "unfavorable",
  "unknown",
]);
export const oodStatusSchema = z.enum([
  "in_distribution",
  "borderline",
  "out_of_distribution",
]);
export const admetVerdictSchema = z.enum(["pass", "caution", "fail"]);

export type AdmetVerdict = z.infer<typeof admetVerdictSchema>;
export type OodStatus = z.infer<typeof oodStatusSchema>;

export const structuralAlertSchema = z.object({
  catalog: z.string(),
  alert_name: z.string(),
  description: z.string().nullable(),
  severity: alertSeveritySchema,
  matched_atom_indices: z.array(z.number().int()),
});

export type StructuralAlert = z.infer<typeof structuralAlertSchema>;

export const admetEndpointSchema = z.object({
  name: z.string(),
  category: admetCategorySchema,
  value: z.number().nullable(),
  unit: z.string().nullable(),
  is_probability: z.boolean(),
  drugbank_percentile: z.number().nullable(),
  interpretation: interpretationSchema.nullable(),
  threshold_note: z.string().nullable(),
});

export type AdmetEndpoint = z.infer<typeof admetEndpointSchema>;

export const physChemSchema = z.object({
  molecular_weight: z.number(),
  heavy_atoms: z.number().int(),
  logp: z.number(),
  tpsa: z.number(),
  hbd: z.number().int(),
  hba: z.number().int(),
  rotatable_bonds: z.number().int(),
  aromatic_rings: z.number().int(),
  qed: z.number(),
  molecular_formula: z.string(),
  lipinski_violations: z.number().int(),
});

export type PhysChem = z.infer<typeof physChemSchema>;

export const oodAssessmentSchema = z.object({
  status: oodStatusSchema,
  max_tanimoto_similarity: z.number(),
  nearest_training_compound: z.string().nullable(),
  training_set: z.string(),
  explanation: z.string(),
});

export const admetResponseSchema = z.object({
  request_id: z.string(),
  molecule_id: z.string().nullable(),
  smiles: z.string(),
  canonical_smiles: z.string(),
  name: z.string().nullable(),
  source_plant_id: z.string().nullable(),
  verdict: admetVerdictSchema,
  verdict_reasons: z.array(z.string()),
  physchem: physChemSchema,
  structural_alerts: z.array(structuralAlertSchema),
  endpoints: z.array(admetEndpointSchema),
  endpoint_count: z.number().int(),
  headline_endpoints: z.object({
    herg: z.number().nullable(),
    dili: z.number().nullable(),
    ames: z.number().nullable(),
    solubility_logs: z.number().nullable(),
  }),
  ood: oodAssessmentSchema,
  boltz_eligible: z.boolean(),
  meta: demoMetaSchema,
});

export type AdmetResponse = z.infer<typeof admetResponseSchema>;

// --- Tab 3: co-folding ------------------------------------------------------

export const targetSummarySchema = z.object({
  target_id: z.string(),
  gene_name: z.string(),
  uniprot_accession: z.string(),
  protein_name: z.string(),
  domain_label: z.string(),
  /** 1-based inclusive [start, end]; the length is part of the contract. */
  residue_span: z.tuple([z.number().int(), z.number().int()]),
  sequence_length: z.number().int(),
  sequence_available: z.boolean(),
  binding_site_residues: z.array(z.string()),
  binding_site_source: z.string().nullable(),
  reference_pdb_ids: z.array(z.string()),
  indication: z.string(),
});

export type TargetSummary = z.infer<typeof targetSummarySchema>;

export const targetListResponseSchema = z.object({
  request_id: z.string(),
  targets: z.array(targetSummarySchema),
  meta: demoMetaSchema,
});

export const confidenceMetricsSchema = z.object({
  iptm: z.number().nullable(),
  ptm: z.number().nullable(),
  plddt_mean: z.number().nullable(),
  ligand_iptm: z.number().nullable(),
});

export const structuralGuardrailsSchema = z.object({
  heavy_atoms: z.number().int(),
  heavy_atom_limit: z.number().int(),
  target_residues: z.number().int(),
  target_residue_limit: z.number().int(),
  affinity_ligands: z.number().int(),
  passed: z.boolean(),
});

export const coFoldingResponseSchema = z.object({
  request_id: z.string(),
  target_id: z.string(),
  gene_name: z.string(),
  molecule_id: z.string().nullable(),
  smiles: z.string(),
  binding_probability_pct: z.number().nullable(),
  predicted_pic50: z.number().nullable(),
  predicted_ic50_um: z.number().nullable(),
  mmcif_path: z.string().nullable(),
  mmcif_url: z.string().nullable(),
  confidence: confidenceMetricsSchema,
  guardrails: structuralGuardrailsSchema,
  provider: z.string(),
  sampling: z.record(z.string(), z.unknown()),
  meta: demoMetaSchema,
});

export type CoFoldingResponse = z.infer<typeof coFoldingResponseSchema>;

// --- Tab 4: QbD optimiser ---------------------------------------------------

export const extractionMethodSchema = z.enum([
  "maceration",
  "ultrasound_assisted",
  "microwave_assisted",
  "supercritical_co2",
  "soxhlet",
]);

export type ExtractionMethod = z.infer<typeof extractionMethodSchema>;

export const extractionConditionSchema = z.object({
  method: extractionMethodSchema,
  temperature_c: z.number(),
  pressure_bar: z.number(),
  time_min: z.number(),
  solvent: z.string(),
  ethanol_fraction: z.number(),
  solid_liquid_ratio: z.number(),
  ultrasound_power_w: z.number(),
  co_solvent_pct: z.number(),
  particle_size_mm: z.number(),
  ph: z.number(),
});

export const extractionOutcomeSchema = z.object({
  bioactive_mg_per_g: z.number(),
  yield_pct: z.number(),
  purity_pct: z.number(),
});

export type ExtractionOutcome = z.infer<typeof extractionOutcomeSchema>;

export const predictionUncertaintySchema = z.object({
  bioactive_sigma: z.number(),
  yield_sigma: z.number(),
  purity_sigma: z.number(),
});

export const qbdPointSchema = z.object({
  point_id: z.string(),
  condition: extractionConditionSchema,
  predicted: extractionOutcomeSchema,
  uncertainty: predictionUncertaintySchema.nullable(),
  measured: extractionOutcomeSchema.nullable(),
  is_observed: z.boolean(),
  on_pareto_front: z.boolean(),
  acquisition_value: z.number().nullable(),
  thermal_degradation_risk: z.boolean(),
});

export type QbDPoint = z.infer<typeof qbdPointSchema>;

export const shapDriverSchema = z.object({
  feature: z.string(),
  response: z.string(),
  mean_abs_shap: z.number(),
  direction: z.enum(["increases", "decreases", "mixed"]),
});

export type ShapDriver = z.infer<typeof shapDriverSchema>;

export const designSpaceWindowSchema = z.object({
  temperature_c: z.tuple([z.number(), z.number()]),
  time_min: z.tuple([z.number(), z.number()]),
  ethanol_fraction: z.tuple([z.number(), z.number()]),
  pressure_bar: z.tuple([z.number(), z.number()]).nullable(),
  thermal_ceiling_c: z.number(),
  purity_specification_pct: z.number(),
  constraint_note: z.string(),
});

export const qbdResponseSchema = z.object({
  request_id: z.string(),
  plant_family: botanicalFamilySchema,
  dataset: z.string(),
  observed_runs: z.number().int(),
  points: z.array(qbdPointSchema),
  next_experiments: z.array(qbdPointSchema),
  shap_drivers: z.array(shapDriverSchema),
  design_space: designSpaceWindowSchema,
  /**
   * Null on purpose. The specification's "50-70% fewer runs" is a claim that
   * needs a closed-loop study nobody has run yet; a number here would be made up.
   */
  experiment_reduction_pct: z.number().nullable(),
  xlsx_export_path: z.string().nullable(),
  meta: demoMetaSchema,
});

export type QbDResponse = z.infer<typeof qbdResponseSchema>;

// --- request bodies ---------------------------------------------------------

export interface MetabolomicsRequest {
  plant_id: string;
  min_intensity?: number;
  verdicts?: PeakVerdict[];
}

export interface AdmetRequestBody {
  molecule_id?: string;
  smiles?: string;
  force_live?: boolean;
}

export interface CoFoldingRequestBody {
  target_id: string;
  molecule_id?: string;
  smiles?: string;
  force_live?: boolean;
}

export interface QbDRequestBody {
  plant_family: BotanicalFamily;
  weight_purity?: number;
  weight_yield?: number;
  weight_bioactivity?: number;
  /** Omit to use the ceiling the family's matrix was measured under. */
  temperature_ceiling_c?: number;
  min_purity_pct?: number;
  n_suggestions?: number;
  force_live?: boolean;
}
