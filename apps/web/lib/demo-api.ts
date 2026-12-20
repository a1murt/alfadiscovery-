/**
 * Typed client for the eight `/v1/discovery/*` endpoints (`/v1/demo/*` is the
 * same router under its internal name).
 *
 * The demo is read-only by design: nothing here uploads a file, creates a job or
 * mutates state. The POST bodies carry analysis parameters, not data - which is
 * why there is no upload path anywhere in this module and must not be one added.
 */

import { API_BASE, request } from "./api";
import {
  admetResponseSchema,
  coFoldingResponseSchema,
  metabolomicsResponseSchema,
  plantDossierResponseSchema,
  plantListResponseSchema,
  qbdResponseSchema,
  targetListResponseSchema,
  type AdmetRequestBody,
  type AdmetResponse,
  type CoFoldingRequestBody,
  type CoFoldingResponse,
  type MetabolomicsRequest,
  type MetabolomicsResponse,
  type QbDRequestBody,
  type QbDResponse,
} from "./demo-schemas";

export const demoApi = {
  listPlants: () => request("/v1/discovery/plants", plantListResponseSchema),

  getPlant: (plantId: string) =>
    request(
      `/v1/discovery/plants/${encodeURIComponent(plantId)}`,
      plantDossierResponseSchema,
    ),

  listTargets: () => request("/v1/discovery/targets", targetListResponseSchema),

  analyzePlant: (body: MetabolomicsRequest): Promise<MetabolomicsResponse> =>
    request("/v1/discovery/metabolomics", metabolomicsResponseSchema, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  checkAdmet: (body: AdmetRequestBody): Promise<AdmetResponse> =>
    request("/v1/discovery/admet", admetResponseSchema, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  coFold: (body: CoFoldingRequestBody): Promise<CoFoldingResponse> =>
    request("/v1/discovery/boltz", coFoldingResponseSchema, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  optimizeQbD: (body: QbDRequestBody): Promise<QbDResponse> =>
    request("/v1/discovery/qbd", qbdResponseSchema, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  /**
   * Absolute URL of a cached complex, for Mol* to fetch directly.
   * `mmcif_url` on a co-folding response is already the right path; this only
   * prefixes the API base so the viewer does not have to know about it.
   */
  structureUrl: (mmcifUrl: string): string =>
    mmcifUrl.startsWith("http") ? mmcifUrl : `${API_BASE}${mmcifUrl}`,

  /**
   * The .xlsx download address the optimiser handed back.
   *
   * Same shape as `structureUrl`: the API returns an app-relative path, and the
   * base prefix belongs to the client, which is the only side that knows
   * whether it is talking through the dev proxy or straight to the API.
   */
  exportUrl: (path: string): string =>
    path.startsWith("http") ? path : `${API_BASE}${path}`,
};
