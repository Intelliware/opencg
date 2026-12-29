// Wire types shared between MCP server and admin UI. Pydantic mirrors in
// packages/shared-py/opencg_shared/types.py — keep in sync.

export interface IdentityContext {
  principal: string;
  roles: readonly string[];
  tenant: string;
}

export type FeedbackRating = "useful" | "partially_useful" | "not_useful";

export interface FeedbackRequest {
  correlation_id: string;
  identity: IdentityContext;
  rating: FeedbackRating;
  /** Default: every fragment the retrieval returned. 1 to 200 entries. */
  entity_ids?: string[];
  /** Up to 1,000 characters. */
  notes?: string;
  channel?: "mcp" | "sandbox" | "api";
}

export interface FeedbackResponse {
  feedback_id: string;
  rated_entity_ids: string[];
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
  /** Keep superseded document versions, ranked after current ones. */
  include_superseded?: boolean;
}

/** Which version of its document a fragment comes from (front matter, plus the status). */
export interface FragmentVersion {
  document_id: string | null;
  version: string | null;
  effective: string | null;
  status: "current" | "superseded";
  supersedes: readonly string[];
  superseded_by: readonly string[];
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
  /** Only on fragments from versioned documents. */
  version?: FragmentVersion;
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
  /** One plain line, at most 300 characters; null when the entity's text yields none. */
  description?: string | null;
  /** The front-matter `owner`, when the document declares one. */
  owner?: string | null;
  /** The front-matter `doc_type`, when the document declares one. */
  doc_type?: string | null;
  /** Mean of each rater's latest score on the current understanding (1-5); null until rated. */
  quality_score?: number | null;
  /** How many people's ratings make up `quality_score`. */
  quality_rating_count?: number;
}

export interface EntityRef {
  entity_id: string;
  title?: string | null;
  source_uri: string;
  description?: string | null;
}

/** `PATCH /entities/{id}` body: new text, or null to reset to the document's own text. */
export interface EntityDescriptionEdit {
  description: string | null;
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

/** How an understanding was written (tokens and hashes stay server-side). */
export interface UnderstandingMeta {
  model?: string | null;
  prompt_version?: string | null;
  generated_at?: string | null;
  /** True when only the first part of the document was read. */
  input_truncated?: boolean;
  /** True when the model's reply was cut to the word limit. */
  clipped?: boolean;
  /** Why the last attempt failed (`timeout`, `provider`, `parse`), if it did. */
  last_error?: string | null;
}

export interface UnderstandingRating {
  score: number;
  comment?: string | null;
  created_at: string;
}

/** `POST /entities/{id}/understanding/rating` body. */
export interface UnderstandingRatingRequest {
  /** 1 (wrong) to 5 (exact). */
  score: 1 | 2 | 3 | 4 | 5;
  /** Optional, at most 500 characters. */
  comment?: string | null;
}

export interface UnderstandingRatingResponse {
  quality_score: number | null;
  quality_rating_count: number;
  my_rating: UnderstandingRating | null;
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
  /** A model's reading of the document, at most 100 words; null on chunks and before generation. */
  understanding?: string | null;
  understanding_meta?: UnderstandingMeta | null;
  /** The caller's own latest rating of the current understanding. */
  my_rating?: UnderstandingRating | null;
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
  /** The passage's document; null for a whole-document point. */
  parent_entity_id?: string | null;
  /** The passage's position in its document; null for a whole-document point. */
  chunk_index?: number | null;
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

// --- Admin: vector projection ----------------------------------------------

export interface VectorProjectionRequest {
  query: string;
  /** 1-100, default 50. */
  top_k?: number;
  filters?: Record<string, unknown> | null;
}

/** A vector hit with its place on the map; coordinates are in [-1, 1]. */
export interface VectorProjectionPoint extends VectorSearchHit {
  /** 1-based position in the list `/search/vector` returns. */
  rank: number;
  x: number;
  y: number;
}

export interface VectorProjectionResponse {
  method: "umap" | "pca" | "none";
  query_point: { x: number; y: number };
  points: readonly VectorProjectionPoint[];
  model: string;
  provider: string;
  tokens_in: number;
  cost_usd?: number | null;
  usage?: UsageEnvelope;
}

// --- Admin: ingestion ------------------------------------------------------

export type SourceRunStatus = "scheduled" | "running" | "retrying" | "failed" | "manual";

/** One configured source of a connector. Never carries its options or secrets. */
export interface SourceStatus {
  name: string;
  classification: string;
  every_minutes?: number | null;
  status: SourceRunStatus;
  last_run_at?: string | null;
  last_status?: "succeeded" | "failed" | null;
  last_error?: string | null;
  next_run_at?: string | null;
  /** Consecutive failures; null when the saved state can't be read. */
  error_count?: number | null;
  /** Chunks whose embedding failed in the last run. */
  embed_errors?: number | null;
}

export interface ConnectorStatus {
  name: string;
  supported: boolean;
  reason?: string;
  sources?: SourceStatus[];
}

export type IngestionRunStatus =
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "interrupted";
export type IngestionRunTrigger = "manual" | "schedule" | "retry";

export interface IngestionRun {
  run_id: string;
  connector: string;
  repo?: string | null;
  started_at: string;
  finished_at?: string | null;
  status: IngestionRunStatus;
  parents?: number;
  chunks?: number;
  tombstoned?: number | null;
  error?: string | null;
  classification?: string;
  requested_by?: string | null;
  /** The configured source's name; null for a one-off run. */
  source?: string | null;
  trigger?: IngestionRunTrigger;
  embed_errors?: number | null;
  kinds_created?: number | null;
  kinds_reused?: number | null;
  concepts_kinded?: number | null;
}

/** One page of run history, newest first. */
export interface IngestionRunPage {
  runs: IngestionRun[];
  /** Opaque cursor for the next page; null on the last page. */
  next_before: string | null;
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
  // The concept's kind as this caller may see it; null when unkinded or hidden.
  kind_id?: string | null;
  // The caller's view community (add-graph-communities, design D6); null on list routes.
  community_id?: string | null;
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

/** An entitled source of a concept, and the document it belongs to. */
export interface ConceptSourceRef {
  entity_id: string;
  title?: string | null;
  document_id: string;
  document_title?: string | null;
}

/** An entitled evidence entity of an edge, with the passage the extractor quoted. */
export interface EvidenceRef extends ConceptSourceRef {
  source_uri?: string | null;
  /** The chunk's headings, joined with " > ". */
  heading_path?: string | null;
  span?: string | null;
}

/** An edge as `GET /graph/edges` lists it: both ends named, with entitled evidence. */
export interface EdgeListItem extends RelationshipEdge {
  evidence_entity_ids: readonly string[];
  from_concept_name: string;
  from_concept_description?: string | null;
  to_concept_name: string;
  to_concept_description?: string | null;
  /** Same entities as `evidence_entity_ids`, in the same order. */
  evidence: readonly EvidenceRef[];
}

export interface EdgeFacetCount {
  value: string;
  count: number;
}

export interface EdgeDocumentFacet extends EdgeFacetCount {
  title?: string | null;
  /** Edges listed under this document by `sort=document` with every filter applied. */
  grouped: number;
}

/**
 * Counts over the visible scan window (`include=facets`). Each list applies
 * the other filters but not its own; `grouped` and the confidence range apply
 * all of them. `documents` is in `sort=document` group order.
 */
export interface EdgeFacets {
  types: readonly EdgeFacetCount[];
  documents: readonly EdgeDocumentFacet[];
  extractors: readonly EdgeFacetCount[];
  confidence_min: number | null;
  confidence_max: number | null;
}

export type EdgeSort = "document" | "confidence" | "newest" | "type";

export interface EdgeListResponse {
  items: readonly EdgeListItem[];
  total: number;
  has_more: boolean;
  limit: number;
  offset: number;
  facets?: EdgeFacets;
}

export interface Neighbour {
  edge: RelationshipEdge;
  peer: ConceptListItem;
  evidence_entity_ids: readonly string[];
  /** Same entities as `evidence_entity_ids`, in the same order; absent from older pipelines. */
  evidence?: readonly EvidenceRef[];
}

/** A view community as a legend or detail panel names it (add-graph-communities, D10). */
export interface CommunitySummaryRef {
  id: string;
  label: string;
  size: number;
}

export interface Community extends CommunitySummaryRef {
  member_ids: readonly string[];
  summary: string | null;
}

export interface CommunityListResponse {
  items: readonly Community[];
  has_more: boolean;
  run: { finished_at: string } | null;
}

export interface ConceptCommunity extends Community {
  nodes: readonly ConceptListItem[];
  edges: readonly RelationshipEdge[];
}

export interface ConceptCommunityResponse {
  community: ConceptCommunity | null;
}

export interface ConceptDetail extends Concept {
  /** Entitled current sources, most recent first; absent from older pipelines. */
  sources?: readonly ConceptSourceRef[];
  neighbours_confirmed: readonly Neighbour[];
  neighbours_candidate: readonly Neighbour[];
  community?: CommunitySummaryRef | null;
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
  communities?: readonly CommunitySummaryRef[];
}

/** A document as a graph lookup shows it (add-document-links, design D7). */
export interface LookupDocumentRef {
  entity_id: string;
  source_uri: string;
  title?: string | null;
  doc_id?: string | null;
}

export interface LookupConceptRef {
  concept_id: string;
  name: string;
}

export interface LookupLink {
  direction: "outgoing" | "incoming";
  type: "refers_to" | "related_to" | "links_to";
  declared_in: string;
  document: LookupDocumentRef;
}

export interface LookupDocument extends LookupDocumentRef {
  concepts: readonly LookupConceptRef[];
  links: readonly LookupLink[];
}

export interface LookupRequest {
  query: string;
  limit?: number;
}

/** `GET /graph/lookup`: visible concepts and documents a query names. */
export interface LookupResponse {
  concepts: readonly ConceptListItem[];
  documents: readonly LookupDocument[];
}

export interface ExtractedConcept {
  name: string;
  description?: string | null;
  aliases?: readonly string[];
  kind?: string | null;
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
  target_kind: "concept" | "edge" | "vocab" | "kind" | "link" | "document_link";
  target_id: string;
  from_state?: string | null;
  to_state?: string | null;
  reason?: string | null;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
}

// --- Audit replay ----------------------------------------------------------

export type ReplayMode = "reconstruct" | "rerun";
export type ReplayOutcome = "verified" | "same" | "diverged" | "unverifiable";

export interface AuditReplayRequest {
  mode?: ReplayMode;
}

export interface ReplayedFragment {
  entity_id: string;
  text_sha256?: string | null;
  decision: string;
  score?: number | null;
  text?: string | null;
  title?: string | null;
  source_uri?: string | null;
  text_withheld: boolean;
}

export interface RankMove {
  entity_id: string;
  before: number;
  after: number;
}

export interface DecisionChange {
  entity_id: string;
  before_decision?: string | null;
  before_reason?: string | null;
  after_decision?: string | null;
  after_reason?: string | null;
}

export interface TextChange {
  entity_id: string;
  before_sha256: string;
  after_sha256: string;
}

export interface ReplayDiff {
  fingerprint: {
    recorded: string | null;
    current: string | null;
  };
  added: readonly string[];
  removed: readonly string[];
  moved: readonly RankMove[];
  decision_changes: readonly DecisionChange[];
  text_changes: readonly TextChange[];
  settings: Record<string, { recorded: unknown; current: unknown }>;
  policy_revisions: {
    recorded: string | null;
    current: string | null;
  };
}

export interface AuditReplayResponse {
  replay_id: number;
  audit_id: number;
  mode: ReplayMode;
  outcome: ReplayOutcome;
  recorded_context_hash: string;
  recomputed_context_hash?: string | null;
  fragments: readonly ReplayedFragment[];
  diff?: ReplayDiff | null;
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
  /** A catalogue ID from `GET /sandbox/models`; unset means the tenant's default. */
  model?: string | null;
}

/** One item of `GET /sandbox/models`. Never carries a base URL or key. */
export type SandboxModelUnavailableReason = "not_configured" | "no_tool_calling";

export interface SandboxModel {
  id: string;
  label: string;
  provider: string;
  model: string;
  default: boolean;
  available: boolean;
  unavailable_reason: SandboxModelUnavailableReason | null;
  /** Null when the capability read failed (unknown). */
  tools: boolean | null;
  thinking: boolean;
  priced: boolean;
}

export interface SandboxLimits {
  max_tool_calls: number;
  max_history_turns: number;
  max_question_chars: number;
  turns_per_hour: number;
}

export interface SandboxAgentLimits {
  max_tool_calls: number;
  max_seconds: number;
  runs_per_hour: number;
  max_goal_chars: number;
  max_input_chars: number;
  max_agents?: number;
}

/** A downstream agent the simulated orchestrator may plan work for (D11). */
export interface SandboxAgentSpec {
  name: string;
  description: string;
}

/** `POST /sandbox/agent` (add-agent-sandbox); `input` and `agents` are data, never instructions. */
export interface SandboxAgentRequest {
  goal: string;
  input?: string | null;
  agents?: readonly SandboxAgentSpec[];
  model?: string | null;
}

export interface SandboxStartEvent {
  correlation_id: string;
  model: string;
  provider: string;
  /** The catalogue entry that runs this question or run. */
  id?: string | null;
  label?: string | null;
  prompt_version: string;
  /** True when the model reports `thinking` and its reasoning text is requested. */
  reasoning_requested: boolean;
  tools: readonly string[];
  limits: SandboxLimits;
  mode?: "chat" | "agent";
  agent_limits?: SandboxAgentLimits | null;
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

/** Why retrieval returned one fragment (D17). Ranks count only what the caller may read, from 1. */
export interface FragmentExplanation {
  label: string;
  entity_id: string;
  final_rank: number;
  dense_rank: number | null;
  dense_score: number | null;
  lexical_rank: number | null;
  lexical_score: number | null;
  fused_score: number;
  rerank_score: number | null;
  /** True when a newer version of this document replaced an older one in the result. */
  replaced_superseded: boolean;
  tokens: number;
}

/** Candidates through each retrieval stage, counted over what the caller may read. */
export interface RetrievalFunnel {
  dense: number;
  lexical: number;
  fused: number;
  /** Only for callers allowed `audit.search`; null otherwise. */
  entitlement_removed: number | null;
  superseded_removed: number;
  beyond_top_k: number;
  rerank_cut: number;
  /** Dropped by compression as a near-duplicate of a kept fragment. */
  duplicate_removed: number;
  budget_cut: number;
  budget_cut_titles: readonly string[];
  returned: number;
}

export interface RetrievalExplanation {
  fragments: readonly FragmentExplanation[];
  funnel: RetrievalFunnel;
}

export type GraphContextRole = "used" | "retrieval" | "linked";

export interface GraphContextNode {
  concept_id: string;
  name: string;
  kind: string | null;
  role: GraphContextRole;
  /** N1, N2, ... in the order the question or run first reached the node. */
  label?: string | null;
  /** The agent step at which the node was first reached (agent runs only). */
  first_step?: number | null;
  /** used: the traverse_graph call that returned it, its start concept and depth. */
  call_id: string | null;
  start_concept_id: string | null;
  depth: number | null;
  /** retrieval: the stage that added it. */
  stage: string | null;
  /** linked: the labels of the fragments whose entities are its evidence. */
  fragments: readonly string[];
}

export interface GraphContextEdge {
  edge_id: string;
  source: string;
  target: string;
  type: string;
  role: GraphContextRole;
  confirmed: boolean;
}

/** The graph involved in the question so far (D15); capped at 40 nodes and 80 edges. */
/** One visit on the navigation path: a fragment or a graph node, in tool-call order. */
export interface GraphPathVisit {
  order: number;
  kind: "fragment" | "node";
  label: string;
  call_id: string;
  step: number | null;
}

export interface SandboxGraphContextEvent {
  nodes: readonly GraphContextNode[];
  edges: readonly GraphContextEdge[];
  omitted_nodes: number;
  omitted_edges: number;
  path?: readonly GraphPathVisit[];
}

// --- Agent sandbox (add-agent-sandbox) -------------------------------------
// The agent's plan, intents and report are its own words, never generated by openCG.

export interface SandboxPlanEvent {
  revision: number;
  turn: number;
  steps: readonly string[];
  /** The agent's stated reason for a revision; null for revision 0. */
  reason: string | null;
}

export interface SandboxStepEvent {
  step: number;
  call_id: string;
  tool: string;
  /** null when the agent called the tool without stating an intent. */
  intent: string | null;
  dead_end: boolean;
  repeat: boolean;
  over_budget: boolean;
  /** A simulate_action call: recorded, never executed (D11). */
  simulated?: boolean;
  /** The downstream agent a simulated action is for. */
  agent?: string | null;
}

export interface SandboxReportFinding {
  text: string;
  citations: readonly string[];
}

export interface SandboxReportCitation {
  label: string;
  kind: "fragment" | "node";
  /** The fragment's entity, or the node's concept. */
  target_id: string;
  title: string | null;
}

/** One piece of work the orchestrator would hand to a downstream agent (D11). */
export interface SandboxWorkItem {
  id: string;
  agent: string;
  action: string;
  inputs: Record<string, unknown> | null;
  /** The context labels (F#, N#) it relies on. */
  context: readonly string[];
  depends_on: readonly string[];
}

export interface SandboxReportEvent {
  outcome: "done" | "partial" | "cannot_complete";
  findings: readonly SandboxReportFinding[];
  work_items?: readonly SandboxWorkItem[];
  gaps: readonly string[];
  next_actions: readonly string[];
  citations: readonly SandboxReportCitation[];
  unknown_citations: readonly string[];
  /** Set by openCG when the run ended without a submitted report, e.g. "no report submitted". */
  reason: string | null;
  budget_reached: boolean;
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
  /** Retrieval's explanation; for the trace only, never in `content` (D17). */
  explanation?: RetrievalExplanation | null;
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
  | { event: "graph_context"; data: SandboxGraphContextEvent }
  | { event: "plan"; data: SandboxPlanEvent }
  | { event: "step"; data: SandboxStepEvent }
  | { event: "report"; data: SandboxReportEvent }
  | { event: "context"; data: SandboxContextEvent }
  | { event: "answer"; data: SandboxAnswerEvent }
  | { event: "usage"; data: SandboxUsageEvent }
  | { event: "error"; data: SandboxErrorEvent };

export type SandboxEventName = SandboxEvent["event"];

// --- Domain ontology -------------------------------------------------------

export type KindOrigin = "induced" | "code" | "manual" | "imported" | "ossie";

export interface CandidateAlias {
  label_id: string;
  value: string;
}

export interface ConceptKind {
  kind_id: string;
  tenant: string;
  name: string;
  definition?: string | null;
  aliases: readonly string[];
  // Only for callers with graph.write, filtered like every other label.
  candidate_aliases?: readonly CandidateAlias[] | null;
  parent_kind_id?: string | null;
  origin: KindOrigin;
  state: EdgeState;
  iri?: string | null;
  created_at: string;
  updated_at: string;
  tombstoned_at?: string | null;
}

export interface LinkType {
  name: string;
  description: string;
  deprecated_at?: string | null;
}

export interface ConceptLink {
  link_id: string;
  tenant: string;
  concept_id: string;
  link_type: string;
  entity_id?: string | null;
  target_iri?: string | null;
  label?: string | null;
  origin: "manual" | "extraction" | "import";
  state: EdgeState;
  confidence?: number | null;
  evidence_entity_ids: readonly string[];
  created_at: string;
  updated_at: string;
  tombstoned_at?: string | null;
}

export type LineageTargetKind = "concept" | "kind" | "kind_label" | "edge" | "link";

export type LineageActivity =
  | "extraction"
  | "code_extraction"
  | "kind_induction"
  | "classification"
  | "name_match"
  | "merge"
  | "edit"
  | "backfill"
  | "import";

export interface LineageInput {
  role: "derived_from" | "used";
  // A catalogue entity, as it stood when the row was written...
  entity_id?: string | null;
  source?: string | null;
  source_uri?: string | null;
  source_revision?: string | null;
  content_hash?: string | null;
  classification?: string | null;
  title?: string | null;
  parent_entity_id?: string | null;
  // ...or another graph element.
  element_kind?: LineageTargetKind | null;
  element_id?: string | null;
}

export interface LineageRow {
  provenance_id: number;
  target_kind: LineageTargetKind;
  target_id: string;
  activity: LineageActivity;
  activity_id: string;
  agent: string;
  detail: Record<string, unknown>;
  at: string;
  // Written by the migration from the state at that time, not when it happened.
  backfilled: boolean;
  // The merged element this row was reached through, when not the target itself.
  via?: { element_kind: LineageTargetKind; element_id: string } | null;
  inputs: readonly LineageInput[];
}

export interface LineageResponse {
  target_kind: LineageTargetKind;
  target_id: string;
  items: readonly LineageRow[];
  // Counts the returned rows only.
  total: number;
}

// --- Ossie import --------------------------------------------------------------

// The counts describe the document, never what the graph already held.
export interface OssieImportResult {
  status: "imported" | "unchanged";
  entity_id: string;
  source_uri: string;
  source_revision: string;
  content_hash: string;
  classification: string;
  model: string;
  ossie_version: "0.1.1" | "0.3.0.dev0";
  datasets: number;
  fields: number;
  metrics: number;
  relationships: number;
  removed_concepts: number;
  removed_edges: number;
  removed_links: number;
}

export {
  type BuildLogLineOptions,
  buildLogLine,
  envFlag,
  type LogFields,
  type LogLevel,
  type LogLine,
  REDACTED,
  redactLogFields,
  redactLogText,
} from "./logging.js";
