// Wire types shared between MCP server and admin UI. Pydantic mirrors in
// packages/shared-py/opencg_shared/types.py — keep in sync.

export interface IdentityContext {
  principal: string;
  roles: readonly string[];
  tenant: string;
}

export interface RetrievalRequest {
  correlation_id: string;
  identity: IdentityContext;
  tool: string;
  query: string;
  /** An integer from 1 to 200. */
  top_k?: number;
  token_budget?: number;
  filters?: Record<string, unknown>;
}

export interface ContextFragment {
  entity_id: string;
  source: string;
  source_uri: string;
  title?: string;
  text: string;
  score: number;
  tokens: number;
  classification: string;
}

export interface StageUsage {
  stage: string;
  model?: string;
  provider?: string;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  /** Estimated USD cost; null when unpriced or the stage made no model call. */
  cost_usd?: number | null;
}

/** Usage for one (provider, model) pair. `cost_usd: null` means unpriced, never free. */
export interface ProviderUsage {
  provider: string;
  model: string;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number | null;
}

export interface UsageEnvelope {
  total_tokens_in: number;
  total_tokens_out: number;
  total_latency_ms: number;
  by_stage: readonly StageUsage[];
  by_provider?: readonly ProviderUsage[];
  /** Sum of the priced entries in `by_provider`. */
  estimated_cost_usd?: number;
  /** False when any `by_provider` entry is unpriced. */
  cost_complete?: boolean;
}

export type CoverageLevel = "strong" | "partial" | "weak" | "none";

/** A content word of the query as the caller typed it, and how many returned fragments contain it. */
export interface CoverageTerm {
  term: string;
  fragments: number;
}

/** How well the returned fragments support the query. */
export interface Coverage {
  level: CoverageLevel;
  terms: readonly CoverageTerm[];
  /** Share of terms with at least one fragment; null with no terms. */
  term_coverage: number | null;
  /** Best dense (cosine) similarity among the returned fragments; null when none came from dense search. */
  top_dense_score: number | null;
  /** Advice for the model; null when the level is strong. */
  note: string | null;
}

export type RoutingStatus = "suggested" | "forwarded" | "failed";

/** Where a data question may be answered: the configured structured-data server. */
export interface Routing {
  server: string;
  tool: string;
  description: string;
  status: RoutingStatus;
  /** Advice for the model; quotes only configured strings. */
  note: string;
  /** The server's text answer after a forward, cut to max_result_chars; null otherwise. */
  result: string | null;
  truncated: boolean;
}

export interface RetrievalResponse {
  correlation_id: string;
  fragments: readonly ContextFragment[];
  usage: UsageEnvelope;
  final_context_hash: string;
  vector_collection?: string;
  vector_snapshot_id?: string;
  /** Null unless the pipeline's retrieval.coverage.enabled is set. */
  coverage?: Coverage | null;
  /** Null unless the pipeline's routing.structured.enabled is set and routing triggered. */
  routing?: Routing | null;
}

export interface AuditRecord {
  id: number;
  created_at: string;
  correlation_id: string;
  tenant: string;
  principal: string;
  roles: readonly string[];
  tool: string;
  query: string;
  candidate_ids: readonly string[];
  final_entity_ids: readonly string[];
  final_context_hash: string;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  outcome: "ok" | "error";
  error_code?: string;
  /** How the principal authenticated; absent on rows written before auth_method was recorded. */
  auth_method?: "oidc" | "none" | "api_key";
  /** Null on rows written before cost was recorded. */
  estimated_cost_usd?: number | null;
  usage_by_provider?: readonly ProviderUsage[] | null;
}

export interface IngestEvent {
  type: "document_created" | "document_updated" | "document_tombstoned";
  tenant: string;
  entity_id: string;
  source: string;
  source_uri: string;
  content_hash: string;
}

// --- Admin: catalog read ---------------------------------------------------

export interface EntityListItem {
  entity_id: string;
  tenant: string;
  source: string;
  source_uri: string;
  title?: string | null;
  classification: string;
  freshness_state: string;
  updated_at: string;
  tombstoned_at?: string | null;
}

export interface EntityRef {
  entity_id: string;
  title?: string | null;
  source_uri: string;
}

export interface EntityLineage {
  parent?: EntityRef | null;
  children: readonly EntityRef[];
}

export interface EntityAuditAppearance {
  id: number;
  created_at: string;
  correlation_id: string;
  tool: string;
  query: string;
  outcome: "ok" | "error";
}

export interface Entity extends EntityListItem {
  body: string;
  content_hash: string;
  metadata: Record<string, unknown>;
  source_revision?: string | null;
  parent_entity_id?: string | null;
  created_at: string;
  ingested_at: string;
  last_verified_at: string;
  lineage: EntityLineage;
  audit_appearances: readonly EntityAuditAppearance[];
}

export interface EntityListResponse {
  items: readonly EntityListItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface EntitySourceCount {
  source: string;
  count: number;
}

/** Visible entity counts per source, count desc then source; `total` is the sum. */
export interface EntitySourceCountsResponse {
  items: readonly EntitySourceCount[];
  total: number;
}

// --- Admin: vector search --------------------------------------------------

export interface VectorSearchHit {
  entity_id: string;
  score: number;
  source: string;
  source_uri: string;
  title?: string | null;
  classification: string;
  snippet: string;
  collection?: string;
}

export interface VectorSearchResponse {
  hits: readonly VectorSearchHit[];
  model: string;
  provider: string;
  tokens_in: number;
  /** Estimated USD cost of the query embedding; null when unpriced. */
  cost_usd?: number | null;
  usage?: UsageEnvelope;
}

// --- Admin: ingestion ------------------------------------------------------

export interface ConnectorStatus {
  name: string;
  supported: boolean;
  reason?: string;
}

export type IngestionRunStatus = "queued" | "running" | "succeeded" | "failed";

export interface IngestionRun {
  run_id: string;
  connector: string;
  repo?: string;
  started_at: string;
  finished_at?: string | null;
  status: IngestionRunStatus;
  parents?: number;
  chunks?: number;
  tombstoned?: number | null;
  error?: string | null;
}

// --- Knowledge graph -------------------------------------------------------

export type EdgeState = "candidate" | "confirmed" | "tombstoned";

export interface RelationshipType {
  name: string;
  description: string;
  inverse?: string | null;
  directed: boolean;
  deprecated_at?: string | null;
}

export interface ConceptListItem {
  concept_id: string;
  tenant: string;
  name: string;
  state: EdgeState;
  confidence?: number | null;
  aliases: readonly string[];
  symbol_id?: string | null;
  symbol_kind?: string | null;
  updated_at: string;
  tombstoned_at?: string | null;
}

export interface Concept extends ConceptListItem {
  dedupe_key: string;
  description?: string | null;
  extractor_version?: string | null;
  source_entity_id?: string | null;
  created_at: string;
}

export interface RelationshipEdge {
  edge_id: string;
  tenant: string;
  type: string;
  from_concept_id: string;
  to_concept_id: string;
  state: EdgeState;
  confidence: number;
  extractor_version?: string | null;
  created_at: string;
  updated_at: string;
  tombstoned_at?: string | null;
}

export interface Neighbour {
  edge: RelationshipEdge;
  peer: ConceptListItem;
  evidence_entity_ids: readonly string[];
}

export interface ConceptDetail extends Concept {
  neighbours_confirmed: readonly Neighbour[];
  neighbours_candidate: readonly Neighbour[];
}

export interface TraverseRequest {
  concept_id: string;
  types?: readonly string[] | null;
  depth?: number;
  limit?: number;
  include_candidates?: boolean;
}

export interface TraverseResponse {
  nodes: readonly ConceptListItem[];
  edges: readonly RelationshipEdge[];
}

export interface ExtractedConcept {
  name: string;
  description?: string | null;
  aliases?: readonly string[];
}

export interface ExtractedRelation {
  from: string;
  relation: string;
  to: string;
  evidence_span?: string | null;
  confidence: number;
}

export interface ExtractionResult {
  concepts: readonly ExtractedConcept[];
  relations: readonly ExtractedRelation[];
}

export interface GraphAuditRow {
  id: number;
  created_at: string;
  actor: string;
  tenant: string;
  target_kind: "concept" | "edge" | "vocab";
  target_id: string;
  from_state?: string | null;
  to_state?: string | null;
  reason?: string | null;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
}

// --- Answer sandbox (add-answer-sandbox, design D6) ------------------------
// `POST /sandbox/chat` takes a SandboxChatRequest and streams server-sent
// events: the `event:` line names one of SandboxEventName and the `data:` line
// is the matching payload below as JSON.

export type SandboxBlockKind = "system" | "history" | "question" | "assistant" | "tool_result";

export interface SandboxHistoryTurn {
  question: string;
  answer: string;
}

export interface SandboxChatRequest {
  question: string;
  history?: readonly SandboxHistoryTurn[];
}

export interface SandboxLimits {
  max_tool_calls: number;
  max_history_turns: number;
  max_question_chars: number;
  turns_per_hour: number;
}

export interface SandboxStartEvent {
  correlation_id: string;
  model: string;
  provider: string;
  prompt_version: string;
  /** True when the model reports `thinking` and its reasoning text is requested. */
  reasoning_requested: boolean;
  tools: readonly string[];
  limits: SandboxLimits;
}

export interface SandboxToolCallRef {
  call_id: string;
  tool: string;
}

export interface SandboxModelTurnEvent {
  turn: number;
  text: string;
  /** The model's own account, when the provider returns one; never generated by openCG. */
  reasoning: string | null;
  tool_calls: readonly SandboxToolCallRef[];
  tools_offered: boolean;
  stop_reason: string | null;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  cost_usd: number | null;
}

export interface SandboxToolCallEvent {
  call_id: string;
  turn: number;
  tool: string;
  arguments: Record<string, unknown> | null;
  /** Set when the provider's arguments were not a JSON object. */
  raw_arguments: string | null;
}

export interface SandboxFragment extends ContextFragment {
  label: string;
}

export interface SandboxToolResultEvent {
  call_id: string;
  tool: string;
  outcome: "ok" | "error";
  error_code: string | null;
  /** The tool result exactly as the model received it. */
  content: string;
  tokens: number;
  fragments: readonly SandboxFragment[];
  audit_id: number | null;
  correlation_id: string | null;
  usage: UsageEnvelope | null;
}

export interface SandboxContextBlock {
  role: "system" | "user" | "assistant" | "tool";
  kind: SandboxBlockKind;
  tokens: number;
  text: string;
}

export interface SandboxContextEvent {
  turn: number;
  blocks: readonly SandboxContextBlock[];
  total_tokens: number;
  tools_offered: readonly string[];
}

export interface SandboxCitation {
  label: string;
  entity_id: string;
  title: string | null;
  source_uri: string;
}

export interface SandboxAnswerEvent {
  text: string;
  citations: readonly SandboxCitation[];
  unknown_citations: readonly string[];
  unused: readonly string[];
  abstained: boolean;
}

export interface SandboxUsageEvent {
  usage: UsageEnvelope;
}

export interface SandboxErrorEvent {
  code: string;
  message: string;
}

export type SandboxEvent =
  | { event: "start"; data: SandboxStartEvent }
  | { event: "model_turn"; data: SandboxModelTurnEvent }
  | { event: "tool_call"; data: SandboxToolCallEvent }
  | { event: "tool_result"; data: SandboxToolResultEvent }
  | { event: "context"; data: SandboxContextEvent }
  | { event: "answer"; data: SandboxAnswerEvent }
  | { event: "usage"; data: SandboxUsageEvent }
  | { event: "error"; data: SandboxErrorEvent };

export type SandboxEventName = SandboxEvent["event"];
