import type { z } from "zod";
import {
  diseaseSearchResponseSchema,
  diseaseTargetsResponseSchema,
  screenCreateResponseSchema,
  screenListResponseSchema,
  screenResultsResponseSchema,
  screenStatusResponseSchema,
  targetDetailSchema,
  targetSearchResponseSchema,
  type DiseaseSearchResponse,
  type DiseaseTargetsResponse,
  type ScreenCreateResponse,
  type ScreenListResponse,
  type ScreenResultsResponse,
  type ScreenStatusResponse,
  type TargetDetail,
  type TargetSearchResponse,
} from "./schemas";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, "") ?? "/api";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly detail: string,
    public readonly requestId?: string,
  ) {
    super(`${status}: ${detail}`);
    this.name = "ApiError";
  }
}

function genRequestId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return Math.random().toString(36).slice(2) + Date.now().toString(36);
}

/**
 * The single HTTP path to the backend: one place that stamps the request id,
 * normalises error bodies and validates the response against its schema.
 * Exported so feature clients (see `demo-api.ts`) reuse it rather than growing a
 * second fetch wrapper that forgets the request id and swallows a parse failure.
 */
export async function request<T>(
  path: string,
  schema: z.ZodSchema<T>,
  init: RequestInit = {},
): Promise<T> {
  const requestId = genRequestId();
  const headers = new Headers(init.headers);
  headers.set("x-request-id", requestId);
  if (init.body !== undefined && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch (err) {
    throw new ApiError(0, `network: ${(err as Error).message}`, requestId);
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore — non-JSON error body
    }
    throw new ApiError(res.status, detail, requestId);
  }

  const json = (await res.json()) as unknown;
  const parsed = schema.safeParse(json);
  if (!parsed.success) {
    throw new ApiError(
      500,
      `response validation failed: ${parsed.error.message}`,
      requestId,
    );
  }
  return parsed.data;
}

export const api = {
  searchTargets: (query: string, limit = 10): Promise<TargetSearchResponse> =>
    request("/v1/targets/search", targetSearchResponseSchema, {
      method: "POST",
      body: JSON.stringify({ query, limit }),
    }),

  resolveTarget: (accession: string): Promise<TargetDetail> =>
    request(
      `/v1/targets/${encodeURIComponent(accession)}/resolve`,
      targetDetailSchema,
      { method: "POST" },
    ),

  createScreen: (input: {
    uniprot_accession: string;
    selected_structure_id?: string | null;
    max_compounds: number;
  }): Promise<ScreenCreateResponse> =>
    request("/v1/screens", screenCreateResponseSchema, {
      method: "POST",
      body: JSON.stringify(input),
    }),

  getScreen: (screenId: string): Promise<ScreenStatusResponse> =>
    request(
      `/v1/screens/${encodeURIComponent(screenId)}`,
      screenStatusResponseSchema,
    ),

  getScreenResults: (screenId: string): Promise<ScreenResultsResponse> =>
    request(
      `/v1/screens/${encodeURIComponent(screenId)}/results`,
      screenResultsResponseSchema,
    ),

  listScreens: (): Promise<ScreenListResponse> =>
    request("/v1/screens", screenListResponseSchema),

  exportUrl: (screenId: string, fmt: "csv" | "sdf" | "pdb" | "pdf"): string =>
    `${API_BASE}/v1/screens/${encodeURIComponent(screenId)}/export.${fmt}`,

  searchDiseases: (query: string, limit = 10): Promise<DiseaseSearchResponse> =>
    request("/v1/diseases/search", diseaseSearchResponseSchema, {
      method: "POST",
      body: JSON.stringify({ query, limit }),
    }),

  getDiseaseTargets: (
    efoId: string,
    size = 25,
  ): Promise<DiseaseTargetsResponse> =>
    request(
      `/v1/diseases/${encodeURIComponent(efoId)}/targets?size=${size}`,
      diseaseTargetsResponseSchema,
    ),
};
