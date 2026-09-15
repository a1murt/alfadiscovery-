import { z } from "zod";

// ---------------------------------------------------------------------------
// Mirrors the Pydantic schemas in apps/api/app/schemas. Every API response is
// validated against one of these — drift between backend and frontend will
// surface immediately at the network boundary.
// ---------------------------------------------------------------------------

export const screenStatusSchema = z.enum([
  "queued",
  "resolving",
  "fetching",
  "prepping",
  "docking",
  "rescoring",
  "validating",
  "done",
  "failed",
]);
export type ScreenStatus = z.infer<typeof screenStatusSchema>;

export const targetSearchHitSchema = z.object({
  uniprot_accession: z.string(),
  gene_name: z.string().nullish(),
  organism: z.string().nullish(),
  protein_name: z.string().nullish(),
});
export type TargetSearchHit = z.infer<typeof targetSearchHitSchema>;

export const targetSearchResponseSchema = z.object({
  request_id: z.string(),
  hits: z.array(targetSearchHitSchema),
});
export type TargetSearchResponse = z.infer<typeof targetSearchResponseSchema>;

export const targetDetailStructureSchema = z.object({
  pdb_id: z.string(),
  source: z.enum(["rcsb", "alphafold"]),
  resolution: z.number().nullish(),
  has_ligand: z.boolean().default(false),
  ligand_ids: z.array(z.string()).default([]),
  label: z.string(),
});
export type TargetDetailStructure = z.infer<typeof targetDetailStructureSchema>;

export const targetDetailSchema = z.object({
  request_id: z.string(),
  uniprot_accession: z.string(),
  gene_name: z.string().nullish(),
  organism: z.string().nullish(),
  protein_name: z.string().nullish(),
  chembl_target_id: z.string().nullish(),
  sequence_length: z.number().nullish(),
  function_text: z.string().nullish(),
  diseases: z.array(z.string()).default([]),
  pfam_domains: z.array(z.string()).default([]),
  structures: z.array(targetDetailStructureSchema).default([]),
});
export type TargetDetail = z.infer<typeof targetDetailSchema>;

export const screenProgressSchema = z.object({
  compounds_total: z.number().default(0),
  compounds_processed: z.number().default(0),
  compounds_passed_filters: z.number().default(0),
  cache_hits: z.number().default(0),
  eta_seconds: z.number().nullish(),
  screen_mode: z.string().nullish(),
  compounds_rejected_filters: z.number().default(0),
  compounds_prep_failed: z.number().default(0),
  compounds_docked: z.number().default(0),
  compounds_dock_failed: z.number().default(0),
  docking_backend: z.string().nullish(),
  site_source: z.string().nullish(),
  site_ligand: z.string().nullish(),
  receptor_chains: z.string().nullish(),
});
export type ScreenProgress = z.infer<typeof screenProgressSchema>;

export const screenCreateResponseSchema = z.object({
  request_id: z.string(),
  screen_id: z.string().uuid(),
  status: screenStatusSchema,
});
export type ScreenCreateResponse = z.infer<typeof screenCreateResponseSchema>;

export const screenStatusResponseSchema = z.object({
  request_id: z.string(),
  screen_id: z.string().uuid(),
  uniprot_accession: z.string(),
  selected_structure_id: z.string().nullish(),
  status: screenStatusSchema,
  progress: screenProgressSchema,
  created_at: z.string(),
  completed_at: z.string().nullish(),
  error_message: z.string().nullish(),
});
export type ScreenStatusResponse = z.infer<typeof screenStatusResponseSchema>;

export const compoundOutSchema = z.object({
  chembl_id: z.string(),
  canonical_smiles: z.string(),
  mw: z.number().nullish(),
  qed: z.number().nullish(),
  sa_score: z.number().nullish(),
  lipinski_pass: z.boolean().nullish(),
  pains_flags: z.array(z.string()).default([]),
  known_ic50_nm: z.number().nullish(),
  known_source: z.string().nullish(),
  activity_type: z.string().nullish(),
  // Free-form ToolUniverse / ADMET payload — shape depends on the tools
  // that ran. We render it through a dedicated component (admet-summary)
  // and keep the schema permissive so adding a new tool on the backend
  // doesn't break frontend validation.
  validation: z.record(z.string(), z.unknown()).nullish(),
});
export type CompoundOut = z.infer<typeof compoundOutSchema>;

export const poseOutSchema = z.object({
  pose_id: z.string().uuid(),
  rank: z.number(),
  diffdock_confidence: z.number().nullish(),
  gnina_cnn_affinity: z.number().nullish(),
  gnina_cnn_score: z.number().nullish(),
  vina_affinity_kcal_mol: z.number().nullish(),
  pose_sdf_ref: z.string(),
  pose_sdf: z.string().nullish(),
});
export type PoseOut = z.infer<typeof poseOutSchema>;

export const resultRowSchema = z.object({
  compound: compoundOutSchema,
  top_pose: poseOutSchema,
  additional_poses: z.array(poseOutSchema).default([]),
});
export type ResultRow = z.infer<typeof resultRowSchema>;

export const screenResultsResponseSchema = z.object({
  request_id: z.string(),
  screen_id: z.string().uuid(),
  status: screenStatusSchema,
  rows: z.array(resultRowSchema),
});
export type ScreenResultsResponse = z.infer<typeof screenResultsResponseSchema>;

export const screenSummarySchema = z.object({
  screen_id: z.string().uuid(),
  uniprot_accession: z.string(),
  status: screenStatusSchema,
  created_at: z.string(),
  completed_at: z.string().nullish(),
  compounds_total: z.number().default(0),
});
export type ScreenSummary = z.infer<typeof screenSummarySchema>;

export const screenListResponseSchema = z.object({
  request_id: z.string(),
  screens: z.array(screenSummarySchema),
});
export type ScreenListResponse = z.infer<typeof screenListResponseSchema>;

// Disease search via Open Targets ----------------------------------------

export const diseaseSearchHitSchema = z.object({
  efo_id: z.string(),
  name: z.string(),
  description: z.string().nullish(),
  therapeutic_areas: z.array(z.string()).default([]),
});
export type DiseaseSearchHit = z.infer<typeof diseaseSearchHitSchema>;

export const diseaseSearchResponseSchema = z.object({
  request_id: z.string(),
  hits: z.array(diseaseSearchHitSchema),
});
export type DiseaseSearchResponse = z.infer<typeof diseaseSearchResponseSchema>;

export const diseaseTargetRowSchema = z.object({
  ensembl_id: z.string(),
  approved_symbol: z.string(),
  approved_name: z.string().nullish(),
  uniprot_accession: z.string().nullish(),
  score: z.number(),
});
export type DiseaseTargetRow = z.infer<typeof diseaseTargetRowSchema>;

export const diseaseTargetsResponseSchema = z.object({
  request_id: z.string(),
  efo_id: z.string(),
  disease_name: z.string().nullish(),
  total: z.number(),
  rows: z.array(diseaseTargetRowSchema),
});
export type DiseaseTargetsResponse = z.infer<typeof diseaseTargetsResponseSchema>;
