import type {
  FeedbackRequest,
  FeedbackResponse,
  LookupRequest,
  LookupResponse,
  RetrievalRequest,
  RetrievalResponse,
  TraverseRequest,
  TraverseResponse,
} from "@opencg/shared";
import { request as undiciRequest } from "undici";
import { traceHeaders } from "./telemetry.js";

export class PipelineRequestError extends Error {
  constructor(
    public readonly statusCode: number,
    public readonly responseBody: string,
  ) {
    super(`pipeline ${statusCode}: ${responseBody}`);
  }

  /** The `code` of a JSON error body (`{"code": …}` or FastAPI's `{"detail": {"code": …}}`). */
  get errorCode(): string | null {
    try {
      const body = JSON.parse(this.responseBody) as Record<string, unknown>;
      const detail = body.detail as Record<string, unknown> | undefined;
      const code =
        body.code ??
        (detail && typeof detail === "object" ? detail.code : undefined);
      return typeof code === "string" ? code : null;
    } catch {
      return null;
    }
  }
}

/** `Authorization` header to forward, if any (the caller's exact value). */
function authHeaders(
  authorization: string | null | undefined,
): Record<string, string> {
  return authorization ? { authorization } : {};
}

// Every outgoing request carries the W3C `traceparent` / `tracestate` of the
// active span (the `mcp.<tool>` span during a tool call), so the pipeline
// continues the same trace. Tool calls also forward the caller's exact
// `Authorization` value (JWT or `ock_` API key) so the pipeline derives the
// identity itself (design D5); with no credential (`none` mode) the header is
// omitted and the pipeline uses its stub identity.
export class PipelineClient {
  constructor(private readonly baseUrl: string) {}

  async retrieve(
    req: RetrievalRequest,
    authorization?: string | null,
  ): Promise<RetrievalResponse> {
    const url = `${this.baseUrl.replace(/\/$/, "")}/retrieve`;
    const res = await undiciRequest(url, {
      method: "POST",
      headers: {
        ...traceHeaders(),
        ...authHeaders(authorization),
        "content-type": "application/json",
        "x-correlation-id": req.correlation_id,
      },
      body: JSON.stringify(req),
    });
    if (res.statusCode >= 400) {
      const body = await res.body.text();
      throw new PipelineRequestError(res.statusCode, body);
    }
    return (await res.body.json()) as RetrievalResponse;
  }

  async submitFeedback(
    req: FeedbackRequest,
    correlationId: string | undefined,
    authorization?: string | null,
  ): Promise<FeedbackResponse> {
    const url = `${this.baseUrl.replace(/\/$/, "")}/feedback`;
    const res = await undiciRequest(url, {
      method: "POST",
      headers: {
        ...traceHeaders(),
        ...authHeaders(authorization),
        "content-type": "application/json",
        ...(correlationId ? { "x-correlation-id": correlationId } : {}),
      },
      body: JSON.stringify(req),
    });
    if (res.statusCode >= 400) {
      const body = await res.body.text();
      throw new PipelineRequestError(res.statusCode, body);
    }
    return (await res.body.json()) as FeedbackResponse;
  }

  async traverse(
    req: TraverseRequest,
    correlationId?: string,
    authorization?: string | null,
  ): Promise<TraverseResponse> {
    const url = new URL(`${this.baseUrl.replace(/\/$/, "")}/graph/traverse`);
    url.searchParams.set("concept_id", req.concept_id);
    if (req.types?.length) {
      url.searchParams.set("types", req.types.join(","));
    }
    if (req.depth !== undefined) {
      url.searchParams.set("depth", String(req.depth));
    }
    if (req.limit !== undefined) {
      url.searchParams.set("limit", String(req.limit));
    }
    if (req.include_candidates !== undefined) {
      url.searchParams.set(
        "include_candidates",
        String(req.include_candidates),
      );
    }
    const headers: Record<string, string> = {
      ...traceHeaders(),
      ...authHeaders(authorization),
    };
    if (correlationId) headers["x-correlation-id"] = correlationId;
    const res = await undiciRequest(url, { headers });
    if (res.statusCode >= 400) {
      const body = await res.body.text();
      throw new PipelineRequestError(res.statusCode, body);
    }
    return (await res.body.json()) as TraverseResponse;
  }

  async lookup(
    req: LookupRequest,
    correlationId?: string,
    authorization?: string | null,
  ): Promise<LookupResponse> {
    const url = new URL(`${this.baseUrl.replace(/\/$/, "")}/graph/lookup`);
    url.searchParams.set("q", req.query);
    if (req.limit !== undefined) {
      url.searchParams.set("limit", String(req.limit));
    }
    const headers: Record<string, string> = {
      ...traceHeaders(),
      ...authHeaders(authorization),
    };
    if (correlationId) headers["x-correlation-id"] = correlationId;
    const res = await undiciRequest(url, { headers });
    if (res.statusCode >= 400) {
      const body = await res.body.text();
      throw new PipelineRequestError(res.statusCode, body);
    }
    return (await res.body.json()) as LookupResponse;
  }

  async health(): Promise<boolean> {
    try {
      const res = await undiciRequest(
        `${this.baseUrl.replace(/\/$/, "")}/healthz`,
        {
          headers: traceHeaders(),
        },
      );
      return res.statusCode === 200;
    } catch {
      return false;
    }
  }
}
