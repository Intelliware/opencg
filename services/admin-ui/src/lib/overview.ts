// The overview's reads (design D4). Each says whether it worked, so a card can
// show a failure naming the service instead of a zero. One read per endpoint per
// render: each is wrapped in React's cache(), so cards in separate Suspense
// boundaries share a call. The shared `list*` helpers in api.ts are unchanged.

import type { ConnectorStatus, EntityListResponse, EntitySourceCountsResponse, IngestionRun } from "@opencg/shared";
import { cache } from "react";

import { type AuditRow, type GraphList, pipelineFetch } from "@/lib/api";
import { PipelineAuthError } from "@/lib/auth/errors";
import { pageRead } from "@/lib/auth/interrupts";
import { OVERVIEW_AUDIT_LIMIT } from "@/lib/overview-stats";

export { OVERVIEW_AUDIT_LIMIT };

/** A read that takes longer than this is shown as a failure. */
export const OVERVIEW_READ_TIMEOUT_MS = 5000;

export type OverviewService = "pipeline" | "ingestion";
export type ReadFailureReason = "unreachable" | "error" | "timeout";

export type Read<T> =
  | { ok: true; data: T }
  | { ok: false; service: OverviewService; reason: ReadFailureReason };

function isTimeout(error: unknown): boolean {
  return error instanceof Error && (error.name === "TimeoutError" || error.name === "AbortError");
}

/**
 * One status-reporting read. A refused connection is `unreachable`, a non-OK
 * answer `error`, a slow one `timeout`. A 401 or 403 is rethrown inside
 * pageRead(), so it still sends the user to sign in or to the permission page.
 * The pipeline answers `/ingestion/*` by proxy, so those name ingestion.
 */
async function statusRead<T>(path: string, action: string, parse: (body: unknown) => T): Promise<Read<T>> {
  const service: OverviewService = path.startsWith("/ingestion/") ? "ingestion" : "pipeline";
  const fail = (reason: ReadFailureReason): Read<T> => ({ ok: false, service, reason });
  return pageRead(async () => {
    let res: Response;
    try {
      res = await pipelineFetch(path, action, { signal: AbortSignal.timeout(OVERVIEW_READ_TIMEOUT_MS) });
    } catch (error) {
      if (error instanceof PipelineAuthError) throw error;
      return fail(isTimeout(error) ? "timeout" : "unreachable");
    }
    if (!res.ok) return fail("error");
    try {
      return { ok: true, data: parse(await res.json()) } satisfies Read<T>;
    } catch (error) {
      return fail(isTimeout(error) ? "timeout" : "error");
    }
  });
}

/** The newest audit rows (queries), shared by the Queries card, the chart, Recent queries and the checklist. */
export const readAudits = cache(() =>
  statusRead(`/audit/recent?limit=${OVERVIEW_AUDIT_LIMIT}`, "view queries", (body) => {
    const items = (body as { items?: AuditRow[] }).items;
    if (!Array.isArray(items)) throw new Error("malformed audit list");
    return items;
  }),
);

/** The visible entity total. */
export const readEntityTotal = cache(() =>
  statusRead("/entities?limit=1", "view entities", (body) => {
    const total = (body as Partial<EntityListResponse>).total;
    if (typeof total !== "number") throw new Error("malformed entity list");
    return total;
  }),
);

/** Visible entity counts per source (`GET /entities/sources`). */
export const readEntitySources = cache(() =>
  statusRead("/entities/sources", "view entities", (body) => {
    const items = (body as Partial<EntitySourceCountsResponse>).items;
    if (!Array.isArray(items)) throw new Error("malformed source counts");
    return items;
  }),
);

/** The candidate relationship total. */
export const readCandidateTotal = cache(() =>
  statusRead("/graph/edges?state=candidate&limit=1", "view relationships", (body) => {
    const total = (body as Partial<GraphList<unknown>>).total;
    if (typeof total !== "number") throw new Error("malformed edge list");
    return total;
  }),
);

export const readConnectors = cache(() =>
  statusRead("/ingestion/connectors", "view connectors", (body) => {
    if (!Array.isArray(body)) throw new Error("malformed connector list");
    return body as ConnectorStatus[];
  }),
);

export const readRecentRuns = cache(() =>
  statusRead("/ingestion/runs/recent", "view ingestion runs", (body) => {
    if (!Array.isArray(body)) throw new Error("malformed run list");
    return body as IngestionRun[];
  }),
);

/** The request's time, taken once per render so every card formats against the same `now`. */
export function requestTime(): number {
  return Date.now();
}
