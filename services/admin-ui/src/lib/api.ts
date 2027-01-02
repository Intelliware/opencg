// Pipeline-service client used by server components and the /api/proxy/**
// route handlers. Shared types live in @opencg/shared. Every call carries the
// signed-in user's access token in `oidc` mode (design D5, D11).

import type {
  ConceptKind,
  ConceptLink,
  ConnectorStatus,
  LinkType,
  LineageResponse,
  LineageTargetKind,
  ProviderUsage,
  Entity,
  EntityListItem,
  EntityListResponse,
  EntitySourceCountsResponse,
  IngestionRun,
  IngestionRunPage,
  ConceptDetail,
  ConceptListItem,
  EdgeFacets,
  EdgeListItem,
  EdgeSort,
  RelationshipType,
  TraverseResponse,
  VectorSearchResponse,
} from "@opencg/shared";

import { cache } from "react";

import { PipelineAuthError } from "@/lib/auth/errors";
import { pageRead } from "@/lib/auth/interrupts";
import { pipelineAuthHeaders } from "@/lib/auth/request";
import { log, newTraceContext, traceparent } from "@/lib/log";
import { isPolicyUnavailable, throwIfPolicyUnavailable } from "@/lib/policy";

export const PIPELINE_URL =
  process.env.OPENCG__PIPELINE__URL || "http://pipeline:8000";

/**
 * Fetch from the pipeline with the signed-in user's access token (none in
 * `none` mode). A 401 or 403 throws PipelineAuthError naming `action`:
 * server-component reads turn it into a redirect or the permission-denied
 * page (pageRead); `/api/proxy/**` route handlers turn it into JSON.
 */
export async function pipelineFetch(path: string, action: string, init: RequestInit = {}): Promise<Response> {
  // Each call gets its own correlation ID and trace context; the pipeline's
  // request line and spans join them, and so does this call's log line.
  const correlationId = crypto.randomUUID();
  const ids = newTraceContext();
  const method = (init.method ?? "GET").toUpperCase();
  // Before the clock and the try: a session-store or IdP failure is not a pipeline call.
  const authHeaders = await pipelineAuthHeaders();
  const started = performance.now();
  const elapsed = () => Math.round(performance.now() - started);
  let res: Response;
  try {
    res = await fetch(`${PIPELINE_URL}${path}`, {
      cache: "no-store",
      ...init,
      headers: {
        ...(init.headers as Record<string, string> | undefined),
        "x-correlation-id": correlationId,
        traceparent: traceparent(ids),
        ...authHeaders,
      },
    });
  } catch (err) {
    // Never the path: it holds entity IDs and search text.
    log(
      "error",
      "pipeline call",
      { action, method, error_type: err instanceof Error ? err.name : typeof err, duration_ms: elapsed() },
      { correlationId, trace: ids },
    );
    throw err;
  }
  log("info", "pipeline call", { action, method, status: res.status, duration_ms: elapsed() }, { correlationId, trace: ids });
  if (res.status === 401 || res.status === 403) throw new PipelineAuthError(res.status, action);
  return res;
}

/** pipelineFetch for server components. */
function readPage(path: string, action: string): Promise<Response> {
  return pageRead(() => pipelineFetch(path, action));
}

export interface AuditRow {
  id: number;
  created_at: string;
  correlation_id: string;
  tenant: string;
  principal: string;
  roles: string[];
  tool: string;
  query: string;
  final_entity_ids: string[];
  candidate_ids: string[];
  final_context_hash: string;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  outcome: "ok" | "error";
  error_code?: string | null;
  /** Null/absent on rows written before cost was recorded. */
  estimated_cost_usd?: number | null;
  usage_by_provider?: ProviderUsage[] | null;
}

// --- Audits ----------------------------------------------------------------

export async function listRecentAudits(limit = 50): Promise<AuditRow[]> {
  const res = await readPage(`/audit/recent?limit=${limit}`, "view queries");
  if (!res.ok) return [];
  const body = (await res.json()) as { items: AuditRow[] };
  return body.items ?? [];
}

/**
 * Cached per request: the page and its generateMetadata both read the record,
 * and each pipeline read writes an access-audit row, so they share one.
 */
export const getAudit = cache(async (id: number): Promise<AuditRow | null> => {
  const res = await readPage(`/audit/${id}`, "view this query");
  if (!res.ok) return null;
  return (await res.json()) as AuditRow;
});

// --- Pipeline readyz (status header on the vector page) -------------------

export interface ReadyzInfo {
  status: string;
  tenant?: string;
  embedding_model?: string;
  vector_size?: number;
}

export async function getReadyz(): Promise<ReadyzInfo | null> {
  try {
    const res = await fetch(`${PIPELINE_URL}/readyz`, { cache: "no-store" });
    if (!res.ok) return null;
    return (await res.json()) as ReadyzInfo;
  } catch {
    return null;
  }
}

// --- Entities --------------------------------------------------------------

export interface ListEntitiesParams {
  source?: string;
  classification?: string;
  freshness_state?: string;
  /** `updated` (newest first, the default) or `quality` (highest first, unrated last). */
  sort?: "updated" | "quality";
  /** Only documents whose quality score is at or below this. */
  quality_max?: number;
  limit?: number;
  offset?: number;
}

export async function listEntities(
  params: ListEntitiesParams = {},
): Promise<EntityListResponse> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  const res = await readPage(`/entities?${qs}`, "view entities");
  if (!res.ok) {
    return { items: [] as EntityListItem[], total: 0, limit: params.limit ?? 50, offset: params.offset ?? 0 };
  }
  return (await res.json()) as EntityListResponse;
}

/**
 * Visible entity counts per source, sorted by count (`GET /entities/sources`).
 * Null when the read fails, so the caller can show its error state.
 */
export async function listEntitySources(): Promise<EntitySourceCountsResponse | null> {
  const res = await readPage("/entities/sources", "view entities");
  if (!res.ok) return null;
  return (await res.json()) as EntitySourceCountsResponse;
}

/** The overview's top-sources rows, linked to the Entities page filtered by source. */
export function topSources(
  sources: EntitySourceCountsResponse | null,
  limit = 5,
): { label: string; value: number; href: string }[] {
  return (sources?.items ?? []).slice(0, limit).map(({ source, count }) => ({
    label: source,
    value: count,
    href: `/entities?source=${encodeURIComponent(source)}`,
  }));
}

export const getEntity = cache(async (entityId: string): Promise<Entity | null> => {
  const res = await readPage(`/entities/${entityId}`, "view this entity");
  if (!res.ok) return null;
  return (await res.json()) as Entity;
});

/** A proxied write's outcome: the pipeline's status and JSON body, or 502 when unreachable. */
export interface PipelineWriteResult<T> {
  status: number;
  body: T | Record<string, unknown>;
}

/** Tombstone an entity; a 401 or 403 still throws PipelineAuthError. */
export async function tombstoneEntity(entityId: string): Promise<PipelineWriteResult<EntityListItem>> {
  let res: Response;
  try {
    res = await pipelineFetch(`/entities/${entityId}`, "tombstone this entity", { method: "DELETE" });
  } catch (error) {
    if (error instanceof PipelineAuthError) throw error;
    return { status: 502, body: { error: "Pipeline is unreachable." } };
  }
  const text = await res.text();
  try {
    return { status: res.status, body: JSON.parse(text) as EntityListItem | Record<string, unknown> };
  } catch {
    // Non-JSON body: keep the status, describe it in the admin UI's own shape.
    return { status: res.status, body: { error: `The pipeline answered HTTP ${res.status}.` } };
  }
}

// --- Vector search ---------------------------------------------------------

export interface VectorSearchInput {
  query: string;
  top_k?: number;
  filters?: Record<string, unknown>;
}

/** The pipeline's vector search response plus its estimated embedding cost. */
export type VectorSearchResult = VectorSearchResponse & {
  /** null = unpriced; absent = a pipeline that predates cost recording. */
  cost_usd?: number | null;
};

export async function vectorSearch(
  input: VectorSearchInput,
): Promise<VectorSearchResult | null> {
  const res = await pipelineFetch("/search/vector", "run a vector search", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!res.ok) return null;
  return (await res.json()) as VectorSearchResult;
}

// --- Ingestion (via pipeline proxy) ----------------------------------------

export async function listConnectors(): Promise<ConnectorStatus[]> {
  const res = await readPage("/ingestion/connectors", "view connectors");
  if (!res.ok) return [];
  return (await res.json()) as ConnectorStatus[];
}

export async function listRecentRuns(): Promise<IngestionRun[]> {
  const res = await readPage("/ingestion/runs/recent", "view ingestion runs");
  if (!res.ok) return [];
  return (await res.json()) as IngestionRun[];
}

export interface ListRunsParams {
  before?: string;
  source?: string;
  status?: string;
  limit?: number;
}

// One page of durable run history, newest first. An unreachable or refusing
// service gives an empty page, like the other list reads.
export async function listRuns(params: ListRunsParams = {}): Promise<IngestionRunPage> {
  const query = new URLSearchParams();
  if (params.before) query.set("before", params.before);
  if (params.source) query.set("source", params.source);
  if (params.status) query.set("status", params.status);
  if (params.limit) query.set("limit", String(params.limit));
  const qs = query.toString();
  const res = await readPage(`/ingestion/runs${qs ? `?${qs}` : ""}`, "view ingestion runs");
  if (!res.ok) return { runs: [], next_before: null };
  return (await res.json()) as IngestionRunPage;
}

export type RunGitResult =
  | { ok: true; run: IngestionRun }
  | { ok: false; status: number; message: string };

// The ingestion service validates repository URLs (scheme, host, local roots)
// and explains rejections; surface that message instead of a bare status.
export async function runGit(repoUrl: string): Promise<RunGitResult> {
  let res: Response;
  try {
    res = await pipelineFetch("/ingestion/git/run", "start an ingestion run", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ repo_url: repoUrl }),
    });
  } catch (error) {
    if (error instanceof PipelineAuthError) throw error;
    return { ok: false, status: 502, message: "Pipeline is unreachable." };
  }
  if (res.ok) return { ok: true, run: (await res.json()) as IngestionRun };
  let message = `Run failed (${res.status})`;
  try {
    const body = (await res.json()) as { detail?: { message?: string; detail?: { message?: string } } };
    // Pipeline forwards ingestion 4xx as {detail: <ingestion body>}.
    message = body.detail?.detail?.message ?? body.detail?.message ?? message;
  } catch {
    // Non-JSON error body: keep the status-only message.
  }
  return { ok: false, status: res.status >= 500 && res.status !== 503 ? 502 : res.status, message };
}

// --- Service status (the help page) ----------------------------------------

export type ServiceState = "answering" | "not-answering";

export interface ServiceStatusResult {
  pipeline: ServiceState;
  ingestion: ServiceState;
}

/** Long enough for a busy service, short enough that a dead one does not hold the page. */
const STATUS_TIMEOUT_MS = 3000;

/**
 * Whether a read answers. A refused connection, a timeout and a non-OK status
 * all count as not answering, as in runGit; a 401 or 403 is rethrown so the
 * page's pageRead() still sends the user to sign in or to the forbidden page.
 */
async function answers(read: () => Promise<Response>): Promise<ServiceState> {
  try {
    return (await read()).ok ? "answering" : "not-answering";
  } catch (error) {
    if (error instanceof PipelineAuthError) throw error;
    return "not-answering";
  }
}

/** The pipeline's readiness, and ingestion's, which the pipeline fronts. */
export async function serviceStatus(): Promise<ServiceStatusResult> {
  const [pipeline, ingestion] = await Promise.all([
    answers(() => fetch(`${PIPELINE_URL}/readyz`, { cache: "no-store", signal: AbortSignal.timeout(STATUS_TIMEOUT_MS) })),
    answers(() =>
      pipelineFetch("/ingestion/connectors", "view connectors", { signal: AbortSignal.timeout(STATUS_TIMEOUT_MS) }),
    ),
  ]);
  return { pipeline, ingestion };
}

// --- Knowledge graph ------------------------------------------------------
// Graph reads throw PolicyUnavailableError on 503 policy_unavailable, so a
// policy outage never renders as an empty graph.

/** `total` counts rows the caller may see in the pipeline's scan window. */
export interface GraphList<T> {
  items: T[];
  total: number;
  has_more?: boolean;
}

async function graphRead(path: string, action: string): Promise<Response> {
  const res = await readPage(path, action);
  await throwIfPolicyUnavailable(res);
  return res;
}

export async function listGraphConcepts(params: {
  state?: string;
  search?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<GraphList<ConceptListItem>> {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") qs.set(key, String(value));
  }
  const res = await graphRead(`/graph/concepts?${qs}`, "view concepts");
  if (!res.ok) return { items: [], total: 0 };
  return (await res.json()) as GraphList<ConceptListItem>;
}

export async function getGraphConcept(id: string): Promise<ConceptDetail | null> {
  const res = await graphRead(`/graph/concepts/${id}`, "view this concept");
  if (!res.ok) return null;
  return (await res.json()) as ConceptDetail;
}

export type GraphEdgeItem = EdgeListItem;

export interface GraphEdgeList extends GraphList<GraphEdgeItem> {
  facets?: EdgeFacets;
}

export async function listGraphEdges(params: {
  state?: string;
  type?: string;
  document_id?: string;
  extractor_version?: string;
  sort?: EdgeSort;
  include?: "facets";
  limit?: number;
  offset?: number;
} = {}): Promise<GraphEdgeList> {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") qs.set(key, String(value));
  }
  const res = await graphRead(`/graph/edges?${qs}`, "view relationships");
  if (!res.ok) return { items: [], total: 0 };
  return (await res.json()) as GraphEdgeList;
}

export interface TraverseParams {
  conceptId: string;
  depth?: number;
  types?: string;
  includeCandidates?: boolean;
  limit?: number;
}

export function traverseQuery(params: TraverseParams): string {
  const qs = new URLSearchParams({ concept_id: params.conceptId });
  if (params.depth !== undefined) qs.set("depth", String(params.depth));
  if (params.types) qs.set("types", params.types);
  if (params.includeCandidates) qs.set("include_candidates", "true");
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  return qs.toString();
}

export async function traverseGraph(params: TraverseParams): Promise<TraverseResponse> {
  const res = await graphRead(`/graph/traverse?${traverseQuery(params)}`, "explore the graph");
  if (!res.ok) return { nodes: [], edges: [] };
  return (await res.json()) as TraverseResponse;
}

export async function listGraphVocabulary(): Promise<RelationshipType[]> {
  const res = await graphRead("/graph/vocab", "view relationship types");
  if (!res.ok) return [];
  const body = (await res.json()) as { items: RelationshipType[] };
  return body.items;
}

// --- Ontology ----------------------------------------------------------------
// Each reader answers ok, missing (404: a hidden item reads the same as a
// missing one) or policy_unavailable (503). 401 and 403 go to pageRead(); any
// other failure throws to the error boundary. None returns an empty list on
// failure.

export type OntologyRead<T> =
  | { status: "ok"; data: T }
  | { status: "missing" }
  | { status: "policy_unavailable" };

async function ontologyRead<T>(path: string, action: string): Promise<OntologyRead<T>> {
  const res = await readPage(path, action);
  if (res.status === 404) return { status: "missing" };
  if (await isPolicyUnavailable(res)) return { status: "policy_unavailable" };
  if (!res.ok) throw new Error(`The pipeline answered ${res.status} when asked to ${action}.`);
  return { status: "ok", data: (await res.json()) as T };
}

/** Visible kinds, read once per request however many components ask. */
export const listKinds = cache(
  async (state = "confirmed,candidate"): Promise<OntologyRead<GraphList<ConceptKind>>> =>
    ontologyRead(`/graph/kinds?${new URLSearchParams({ state, limit: "500" })}`, "view kinds"),
);

export function getKind(id: string): Promise<OntologyRead<ConceptKind>> {
  return ontologyRead(`/graph/kinds/${encodeURIComponent(id)}`, "view this kind");
}

export interface ConceptsByKindParams {
  kindId?: string;
  unkinded?: boolean;
  search?: string;
  state?: string;
  limit?: number;
  offset?: number;
}

export function listConceptsByKind(params: ConceptsByKindParams = {}): Promise<OntologyRead<GraphList<ConceptListItem>>> {
  const qs = new URLSearchParams();
  if (params.kindId) qs.set("kind_id", params.kindId);
  if (params.unkinded) qs.set("unkinded", "true");
  if (params.search) qs.set("search", params.search);
  if (params.state) qs.set("state", params.state);
  qs.set("limit", String(params.limit ?? 50));
  qs.set("offset", String(params.offset ?? 0));
  return ontologyRead(`/graph/concepts?${qs}`, "view concepts");
}

export function getConceptLinks(conceptId: string): Promise<OntologyRead<{ items: ConceptLink[]; total: number }>> {
  return ontologyRead(`/graph/concepts/${encodeURIComponent(conceptId)}/links`, "view this concept's links");
}

export function getLineage(targetKind: LineageTargetKind, targetId: string): Promise<OntologyRead<LineageResponse>> {
  return ontologyRead(`/graph/lineage/${targetKind}/${encodeURIComponent(targetId)}`, "view lineage");
}

export function listLinkVocab(): Promise<OntologyRead<{ items: LinkType[] }>> {
  return ontologyRead("/graph/link-vocab", "view link types");
}
