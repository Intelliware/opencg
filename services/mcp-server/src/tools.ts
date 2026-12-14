// MCP tool schemas + handlers. `search` and `get_entity` are stubs: registered (so `tools/list` returns the v0 surface) but throw a
// `not_implemented_in_mvp` error if called.

import { randomUUID } from "node:crypto";
import type {
  FeedbackRating,
  FeedbackResponse,
  LookupRequest,
  LookupResponse,
  RetrievalRequest,
  RetrievalResponse,
  TraverseRequest,
  TraverseResponse,
} from "@opencg/shared";
import type { Caller } from "./auth.js";
import type { McpConfig } from "./config.js";
import {
  PipelineRequestError,
  type PipelineClient,
} from "./pipeline-client.js";

export type ToolName =
  | "search"
  | "retrieve_for_context"
  | "get_entity"
  | "traverse_graph"
  | "submit_feedback"
  | "lookup_graph";

export interface ToolDefinition {
  name: `opencg/${ToolName}`;
  description: string;
  inputSchema: Record<string, unknown>;
}

/** One filter value: the same rule `validateFilters` applies at call time. */
const FILTER_VALUE_SCHEMA = {
  oneOf: [
    { type: "string", minLength: 1 },
    { type: "array", minItems: 1, items: { type: "string", minLength: 1 } },
  ],
};

export const TOOL_DEFINITIONS: ToolDefinition[] = [
  {
    name: "opencg/retrieve_for_context",
    description:
      "Retrieve context fragments from the knowledge catalogue for a natural language query. Returns ordered fragments fitting a token budget, and a correlation_id that links back to the immutable audit record.",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", description: "Natural language query." },
        top_k: { type: "integer", minimum: 1, maximum: 200, default: 20 },
        token_budget: { type: "integer", minimum: 100, default: 4000 },
        filters: {
          type: "object",
          description:
            "Narrow the search. Each key takes one value or a list; access control still applies.",
          properties: {
            source: FILTER_VALUE_SCHEMA,
            classification: FILTER_VALUE_SCHEMA,
          },
          additionalProperties: false,
        },
        include_superseded: {
          type: "boolean",
          default: false,
          description:
            "Also return superseded versions of documents, ranked after the current ones. Use it when the question asks about earlier versions or what changed.",
        },
      },
      required: ["query"],
      additionalProperties: false,
    },
  },
  {
    name: "opencg/search",
    description:
      "Lightweight search returning entity IDs + scores. (Not implemented in thin MVP.)",
    inputSchema: {
      type: "object",
      properties: { query: { type: "string" }, top_k: { type: "integer" } },
      required: ["query"],
      additionalProperties: false,
    },
  },
  {
    name: "opencg/get_entity",
    description: "Fetch a single entity by ID. (Not implemented in thin MVP.)",
    inputSchema: {
      type: "object",
      properties: { entity_id: { type: "string" } },
      required: ["entity_id"],
      additionalProperties: false,
    },
  },
  {
    name: "opencg/traverse_graph",
    description:
      "Traverse confirmed named relationships from a starting concept. Candidate edges are excluded unless include_candidates is true.",
    inputSchema: {
      type: "object",
      properties: {
        concept_id: { type: "string" },
        types: { type: "array", items: { type: "string" } },
        depth: { type: "integer", minimum: 1, maximum: 4, default: 2 },
        limit: { type: "integer", minimum: 1, maximum: 200, default: 50 },
        include_candidates: { type: "boolean", default: false },
      },
      required: ["concept_id"],
      additionalProperties: false,
    },
  },
  {
    name: "opencg/lookup_graph",
    description:
      "Look up graph IDs. Pass a concept name or alias, or a document reference: an entity_id or source_uri from retrieve_for_context, or a document's front-matter id. Returns matching concepts (their concept_id is what traverse_graph takes) and matching documents with the concepts they contribute to and the links they declare (refers_to, related_to, links_to) in both directions. Only what the caller may read is returned.",
    inputSchema: {
      type: "object",
      properties: {
        query: {
          type: "string",
          minLength: 1,
          maxLength: 500,
          description:
            "A concept name or alias, or a document's entity_id, source_uri or id.",
        },
        limit: { type: "integer", minimum: 1, maximum: 50, default: 10 },
      },
      required: ["query"],
      additionalProperties: false,
    },
  },
  {
    name: "opencg/submit_feedback",
    description:
      "Rate how useful a prior retrieval was, using the correlation_id that retrieve_for_context returned. Rates every fragment it returned, or only entity_ids. You can rate only your own recent retrievals, and only fragments you were given.",
    inputSchema: {
      type: "object",
      properties: {
        correlation_id: {
          type: "string",
          description: "The correlation_id of your retrieval.",
        },
        rating: {
          type: "string",
          enum: ["useful", "partially_useful", "not_useful"],
        },
        entity_ids: {
          type: "array",
          items: { type: "string", minLength: 1 },
          minItems: 1,
          maxItems: 200,
          description:
            "Rate only these fragments (default: every fragment returned).",
        },
        notes: { type: "string", maxLength: 1000 },
      },
      required: ["correlation_id", "rating"],
      additionalProperties: false,
    },
  },
];

/**
 * Tools `callTool` runs end to end; the others throw `not_implemented_in_mvp`.
 * Exported to `packages/shared/mcp-tools.json` so the pipeline's answer sandbox
 * offers a model exactly these (add-answer-sandbox D2).
 */
export const IMPLEMENTED_TOOLS: readonly ToolName[] = [
  "retrieve_for_context",
  "lookup_graph",
  "traverse_graph",
  "submit_feedback",
];

export class NotImplementedInMvpError extends Error {
  code = "not_implemented_in_mvp" as const;
}

export class ConceptNotFoundError extends Error {
  code = "concept_not_found" as const;
}

/** Bad tool arguments: counted as `outcome="rejected"`. */
export class ToolValidationError extends Error {
  code = "invalid_arguments" as const;
}

export class UnknownToolError extends Error {
  code = "unknown_tool" as const;
}

/** The caller could not be authenticated (stdio without a valid token, pipeline 401). */
export class UnauthenticatedError extends Error {
  code = "unauthenticated" as const;
}

/**
 * The tools this server offers under `config`: every definition, less
 * `opencg/lookup_graph` when OPENCG__MCP__GRAPH_LOOKUP is false. `tools/list`,
 * dispatch and the metric label all use it, so a disabled tool is unknown everywhere.
 */
export function listTools(
  config: Pick<McpConfig, "graphLookup">,
): ToolDefinition[] {
  return TOOL_DEFINITIONS.filter(
    (t) => t.name !== "opencg/lookup_graph" || config.graphLookup,
  );
}

/** `opencg/retrieve_for_context` → `retrieve_for_context`; anything not offered → `unknown`. */
export function toolLabel(
  name: string,
  config?: Pick<McpConfig, "graphLookup">,
): string {
  const offered = config ? listTools(config) : TOOL_DEFINITIONS;
  return offered.some((t) => t.name === name)
    ? name.replace(/^opencg\//, "")
    : "unknown";
}

export interface RetrieveContextArgs {
  query: string;
  top_k?: number;
  token_budget?: number;
  filters?: Record<string, unknown>;
  include_superseded?: boolean;
}

export interface ToolCallContext {
  correlationId?: string;
  config: McpConfig;
  pipeline: PipelineClient;
  /** Authenticated caller; absent → the stub identity (`none` mode, no forwarded token). */
  caller?: Caller;
}

function callerOf(ctx: ToolCallContext): Caller {
  return (
    ctx.caller ?? {
      principal: ctx.config.identity.principal,
      roles: ctx.config.identity.roles,
      tenant: ctx.config.tenant,
      authMethod: "none",
      authorization: null,
    }
  );
}

export async function callTool(
  name: string,
  args: unknown,
  ctx: ToolCallContext,
): Promise<
  | RetrievalResponse
  | TraverseResponse
  | LookupResponse
  | FeedbackResponse
  | Record<string, unknown>
> {
  if (!listTools(ctx.config).some((t) => t.name === name)) {
    throw new UnknownToolError(`Unknown tool: ${name}`);
  }
  switch (name) {
    case "opencg/retrieve_for_context":
      return retrieveForContext(args as RetrieveContextArgs, ctx);
    case "opencg/traverse_graph":
      return traverseGraph(args as TraverseRequest, ctx);
    case "opencg/lookup_graph":
      return lookupGraph(args as LookupRequest, ctx);
    case "opencg/submit_feedback":
      return submitFeedback(args as FeedbackArgs, ctx);
    case "opencg/search":
    case "opencg/get_entity":
      throw new NotImplementedInMvpError(`${name} ships in a follow-up change`);
    default:
      throw new UnknownToolError(`Unknown tool: ${name}`);
  }
}

async function traverseGraph(
  args: TraverseRequest,
  ctx: ToolCallContext,
): Promise<TraverseResponse> {
  if (!args || typeof args.concept_id !== "string" || !args.concept_id.trim()) {
    throw new ToolValidationError(
      "concept_id is required and must be a non-empty string",
    );
  }
  try {
    return await ctx.pipeline.traverse(
      {
        concept_id: args.concept_id,
        ...(args.types !== undefined ? { types: args.types } : {}),
        ...(args.depth !== undefined ? { depth: args.depth } : {}),
        ...(args.limit !== undefined ? { limit: args.limit } : {}),
        ...(args.include_candidates !== undefined
          ? { include_candidates: args.include_candidates }
          : {}),
      },
      ctx.correlationId,
      callerOf(ctx).authorization,
    );
  } catch (error) {
    if (error instanceof PipelineRequestError && error.statusCode === 404) {
      throw new ConceptNotFoundError(`concept not found: ${args.concept_id}`);
    }
    throw error;
  }
}

interface FeedbackArgs {
  correlation_id?: unknown;
  rating?: unknown;
  entity_ids?: unknown;
  notes?: unknown;
}

const RATINGS: readonly string[] = ["useful", "partially_useful", "not_useful"];

/** The pipeline's own rules for `POST /feedback`, checked before any call. */
async function submitFeedback(
  args: FeedbackArgs,
  ctx: ToolCallContext,
): Promise<FeedbackResponse> {
  if (
    !args ||
    typeof args.correlation_id !== "string" ||
    !args.correlation_id.trim()
  ) {
    throw new ToolValidationError(
      "correlation_id is required and must be a non-empty string",
    );
  }
  if (typeof args.rating !== "string" || !RATINGS.includes(args.rating)) {
    throw new ToolValidationError(
      "rating must be useful, partially_useful or not_useful",
    );
  }
  if (
    args.notes !== undefined &&
    (typeof args.notes !== "string" || args.notes.length > 1000)
  ) {
    throw new ToolValidationError(
      "notes must be a string of at most 1000 characters",
    );
  }
  if (args.entity_ids !== undefined) {
    const ids = args.entity_ids;
    if (
      !Array.isArray(ids) ||
      ids.length < 1 ||
      ids.length > 200 ||
      !ids.every((i) => typeof i === "string" && i.length > 0)
    ) {
      throw new ToolValidationError(
        "entity_ids must be 1 to 200 non-empty strings",
      );
    }
  }
  const caller = callerOf(ctx);
  return await ctx.pipeline.submitFeedback(
    {
      correlation_id: args.correlation_id,
      identity: {
        principal: caller.principal,
        roles: caller.roles,
        tenant: caller.tenant,
      },
      rating: args.rating as FeedbackRating,
      ...(args.entity_ids !== undefined
        ? { entity_ids: args.entity_ids as string[] }
        : {}),
      ...(args.notes !== undefined ? { notes: args.notes as string } : {}),
      channel: "mcp",
    },
    ctx.correlationId,
    caller.authorization,
  );
}

// eslint-disable-next-line no-control-regex
const CONTROL_CHARACTER = /[\u0000-\u001f\u007f-\u009f]/;

/** The pipeline's own rules for `GET /graph/lookup`, checked before any call. */
async function lookupGraph(
  args: LookupRequest,
  ctx: ToolCallContext,
): Promise<LookupResponse> {
  if (!args || typeof args.query !== "string") {
    throw new ToolValidationError("query is required and must be a string");
  }
  const query = args.query.trim();
  if (!query || query.length > 500) {
    throw new ToolValidationError("query must be 1 to 500 characters");
  }
  if (CONTROL_CHARACTER.test(query)) {
    throw new ToolValidationError("query must not contain control characters");
  }
  if (args.limit !== undefined) {
    if (!Number.isInteger(args.limit) || args.limit < 1 || args.limit > 50) {
      throw new ToolValidationError("limit must be an integer from 1 to 50");
    }
  }
  return await ctx.pipeline.lookup(
    { query, ...(args.limit !== undefined ? { limit: args.limit } : {}) },
    ctx.correlationId,
    callerOf(ctx).authorization,
  );
}

async function retrieveForContext(
  args: RetrieveContextArgs,
  ctx: ToolCallContext,
): Promise<RetrievalResponse> {
  if (!args || typeof args.query !== "string" || !args.query.trim()) {
    throw new ToolValidationError(
      "query is required and must be a non-empty string",
    );
  }
  validateTopK(args.top_k);
  validateFilters(args.filters);
  if (
    args.include_superseded !== undefined &&
    typeof args.include_superseded !== "boolean"
  ) {
    throw new ToolValidationError("include_superseded must be a boolean");
  }
  const correlation_id = ctx.correlationId || randomUUID();
  const caller = callerOf(ctx);
  // In `none` mode this is the stub identity the pipeline uses; with a
  // forwarded token the pipeline ignores it and derives identity from the token.
  const req: RetrievalRequest = {
    correlation_id,
    identity: {
      principal: caller.principal,
      roles: caller.roles,
      tenant: caller.tenant,
    },
    tool: "retrieve_for_context",
    query: args.query,
    ...(args.top_k !== undefined ? { top_k: args.top_k } : {}),
    ...(args.token_budget !== undefined
      ? { token_budget: args.token_budget }
      : {}),
    ...(args.filters !== undefined ? { filters: args.filters } : {}),
    ...(args.include_superseded !== undefined
      ? { include_superseded: args.include_superseded }
      : {}),
  };
  return await ctx.pipeline.retrieve(req, caller.authorization);
}

/** The advertised `top_k` range, which the pipeline also enforces. */
function validateTopK(topK: unknown): void {
  if (topK === undefined) return;
  if (
    !Number.isInteger(topK) ||
    (topK as number) < 1 ||
    (topK as number) > 200
  ) {
    throw new ToolValidationError("top_k must be an integer from 1 to 200");
  }
}

const FILTER_KEYS = new Set(["source", "classification"]);

/** The declared `filters` keys, each a non-empty string or list of them (design D6). */
function validateFilters(filters: unknown): void {
  if (filters === undefined) return;
  if (
    filters === null ||
    typeof filters !== "object" ||
    Array.isArray(filters)
  ) {
    throw new ToolValidationError("filters must be an object");
  }
  for (const [key, value] of Object.entries(filters)) {
    if (!FILTER_KEYS.has(key)) {
      throw new ToolValidationError(
        `unknown filter "${key}"; supported filters: ${[...FILTER_KEYS].join(", ")}`,
      );
    }
    const values = typeof value === "string" ? [value] : value;
    if (
      !Array.isArray(values) ||
      values.length === 0 ||
      !values.every((v) => typeof v === "string" && v.length > 0)
    ) {
      throw new ToolValidationError(
        `filter "${key}" must be a non-empty string or a non-empty list of strings`,
      );
    }
  }
}
