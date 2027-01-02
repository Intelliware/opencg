"""Wire types shared between Python services. Mirrors packages/shared/src/index.ts."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer


class IdentityContext(BaseModel):
    model_config = ConfigDict(frozen=True)
    principal: str
    roles: tuple[str, ...]
    tenant: str


class RetrievalRequest(BaseModel):
    correlation_id: str
    identity: IdentityContext
    tool: str
    query: str
    # The 200 ceiling bounds the candidate list, the OPA batch and the audit row.
    top_k: int = Field(default=20, ge=1, le=200)
    token_budget: int = 4000
    filters: dict[str, Any] = Field(default_factory=dict)
    # Keep superseded document versions, ranked after current ones.
    include_superseded: bool = Field(default=False, strict=True)


FeedbackRating = Literal["useful", "partially_useful", "not_useful"]


class FeedbackRequest(BaseModel):
    """POST /feedback (add-usage-feedback). `entity_ids` omitted rates every fragment returned."""

    correlation_id: str
    identity: IdentityContext
    rating: FeedbackRating
    entity_ids: list[str] | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = Field(default=None, max_length=1000)
    channel: Literal["mcp", "sandbox", "api"] = "mcp"


class FeedbackResponse(BaseModel):
    feedback_id: str
    rated_entity_ids: list[str]


class FragmentVersion(BaseModel):
    """Which version of its document a fragment comes from. Every field but `status`
    is the document's own front matter; `status` is what the catalogue holds."""

    document_id: str | None = None
    version: str | None = None
    effective: str | None = None
    status: Literal["current", "superseded"]
    supersedes: list[str] = Field(default_factory=list)
    superseded_by: list[str] = Field(default_factory=list)


class ContextFragment(BaseModel):
    entity_id: str
    source: str
    source_uri: str
    title: str | None = None
    text: str
    score: float
    tokens: int
    classification: str = "internal"
    version: FragmentVersion | None = None

    @model_serializer(mode="wrap")
    def _omit_unset_version(self, handler):
        """Only fragments from versioned documents carry a `version` key, so every
        other fragment, and the tokens the model reads, stay as they were."""
        data = handler(self)
        if self.version is None and isinstance(data, dict):
            data.pop("version", None)
        return data


class StageUsage(BaseModel):
    stage: str
    model: str | None = None
    provider: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    # Estimated USD cost; None when the (provider, model) pair is unpriced
    # or the stage made no model call.
    cost_usd: float | None = None


class ProviderUsage(BaseModel):
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    # None means unpriced (no price entry), never "free".
    cost_usd: float | None = None


class UsageEnvelope(BaseModel):
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    total_latency_ms: int = 0
    by_stage: list[StageUsage] = Field(default_factory=list)
    by_provider: list[ProviderUsage] = Field(default_factory=list)
    # Sum of the priced entries in by_provider.
    estimated_cost_usd: float = 0.0
    # False when any by_provider entry is unpriced.
    cost_complete: bool = True


def summarise_by_provider(stages: list[StageUsage]) -> tuple[list[ProviderUsage], float, bool]:
    """Fold model-calling stages into one entry per (provider, model).

    Returns (by_provider, estimated_cost_usd, cost_complete). Stages without a
    provider and model (no model call) are skipped.
    """
    order: list[tuple[str, str]] = []
    acc: dict[tuple[str, str], ProviderUsage] = {}
    unpriced: set[tuple[str, str]] = set()
    for st in stages:
        if not st.provider or not st.model:
            continue
        key = (st.provider, st.model)
        if key not in acc:
            order.append(key)
            acc[key] = ProviderUsage(provider=st.provider, model=st.model, cost_usd=0.0)
        entry = acc[key]
        entry.tokens_in += st.tokens_in
        entry.tokens_out += st.tokens_out
        if st.cost_usd is None:
            unpriced.add(key)
        else:
            entry.cost_usd = (entry.cost_usd or 0.0) + st.cost_usd
    for key in unpriced:
        acc[key].cost_usd = None
    by_provider = [acc[k] for k in order]
    for entry in by_provider:
        if entry.cost_usd is not None:
            entry.cost_usd = round(entry.cost_usd, 6)
    total = round(sum(e.cost_usd for e in by_provider if e.cost_usd is not None), 6)
    return by_provider, total, not unpriced


CoverageLevel = Literal["strong", "partial", "weak", "none"]


class CoverageTerm(BaseModel):
    # A content word of the query as the caller typed it, and how many returned
    # fragments contain it (title or text).
    term: str
    fragments: int


class RetrievalPlan(BaseModel):
    """How one query is retrieved (add-intent-classifier): fusion weights per leg
    (0 skips the leg), preferred sources (a soft boost) and an advisory graph depth.
    The defaults are today's retrieval. Pipeline-internal, not on the wire."""

    dense: float = 1.0
    keyword: float = 1.0
    sources: list[str] = []
    graph_depth: int = 0


class Coverage(BaseModel):
    """How well the returned fragments support the query (add-answerability-check)."""

    level: CoverageLevel
    terms: list[CoverageTerm] = Field(default_factory=list)
    # Share of terms with at least one fragment; None with no terms.
    term_coverage: float | None = None
    # Best dense (cosine) similarity among the returned fragments; None when none came
    # from dense search.
    top_dense_score: float | None = None
    # Advice for the model; None when the level is strong.
    note: str | None = None


RoutingStatus = Literal["suggested", "forwarded", "failed"]


class Routing(BaseModel):
    """Where a data question may be answered (add-structured-data-routing)."""

    # The configured structured-data server's name, its tool and its one-line description.
    server: str
    tool: str
    description: str = ""
    status: RoutingStatus
    # Advice for the model; quotes only configured strings.
    note: str
    # The server's text answer after a forward, cut to max_result_chars; None otherwise.
    result: str | None = None
    truncated: bool = False


class RetrievalResponse(BaseModel):
    correlation_id: str
    fragments: list[ContextFragment]
    usage: UsageEnvelope
    final_context_hash: str
    vector_collection: str | None = None
    vector_snapshot_id: str | None = None
    # None unless retrieval.coverage.enabled.
    coverage: Coverage | None = None
    # None unless routing.structured.enabled and routing triggered for an allowed caller.
    routing: Routing | None = None


class AuditRecord(BaseModel):
    id: int
    created_at: datetime
    correlation_id: str
    tenant: str
    principal: str
    roles: list[str]
    tool: str
    query: str
    candidate_ids: list[str]
    final_entity_ids: list[str]
    final_context_hash: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    outcome: Literal["ok", "error"]
    error_code: str | None = None
    # Null on rows written before cost was recorded.
    estimated_cost_usd: float | None = None
    usage_by_provider: list[ProviderUsage] | None = None
    # oidc | none | api_key; null on rows written before identity was recorded.
    auth_method: str | None = None


class IngestEvent(BaseModel):
    type: Literal["document_created", "document_updated", "document_tombstoned"]
    tenant: str
    entity_id: str
    source: str
    source_uri: str
    content_hash: str


# --- Admin: catalog read ---------------------------------------------------


class EntityListItem(BaseModel):
    entity_id: str
    tenant: str
    source: str
    source_uri: str
    title: str | None = None
    classification: str
    freshness_state: str
    updated_at: datetime
    tombstoned_at: datetime | None = None
    # add-entity-descriptions: one plain line (at most 300 characters) from the
    # entity's own text or an admin's edit; the front-matter owner and doc_type.
    description: str | None = None
    owner: str | None = None
    doc_type: str | None = None
    # add-document-understanding: the mean of each rater's latest score on the
    # current understanding (1.00-5.00), null until the first rating.
    quality_score: float | None = None
    quality_rating_count: int = 0


class EntityRef(BaseModel):
    entity_id: str
    title: str | None = None
    source_uri: str
    description: str | None = None


class EntityLineage(BaseModel):
    parent: EntityRef | None = None
    children: list[EntityRef] = Field(default_factory=list)


class EntityAuditAppearance(BaseModel):
    id: int
    created_at: datetime
    correlation_id: str
    tool: str
    query: str
    outcome: Literal["ok", "error"]


class UnderstandingMeta(BaseModel):
    """How an understanding was written. Tokens and hashes stay off the wire (D8)."""

    model: str | None = None
    prompt_version: str | None = None
    generated_at: datetime | None = None
    input_truncated: bool = False
    clipped: bool = False
    # The reason the last attempt failed (`timeout`, `provider`, `parse`), if it did.
    last_error: str | None = None


class UnderstandingRating(BaseModel):
    score: int
    comment: str | None = None
    created_at: datetime


class UnderstandingRatingRequest(BaseModel):
    """`POST /entities/{id}/understanding/rating` body."""

    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=500)


class UnderstandingRatingResponse(BaseModel):
    quality_score: float | None = None
    quality_rating_count: int = 0
    my_rating: UnderstandingRating | None = None


class Entity(EntityListItem):
    body: str
    content_hash: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_revision: str | None = None
    parent_entity_id: str | None = None
    created_at: datetime
    ingested_at: datetime
    last_verified_at: datetime
    lineage: EntityLineage = Field(default_factory=EntityLineage)
    audit_appearances: list[EntityAuditAppearance] = Field(default_factory=list)
    # add-document-understanding: documents only; null on chunks.
    understanding: str | None = None
    understanding_meta: UnderstandingMeta | None = None
    my_rating: UnderstandingRating | None = None


class EntityListResponse(BaseModel):
    items: list[EntityListItem]
    total: int
    limit: int
    offset: int


class EntitySourceCount(BaseModel):
    source: str
    count: int


class EntitySourceCountsResponse(BaseModel):
    """Visible entity counts per source, count desc then source; `total` is the sum."""

    items: list[EntitySourceCount]
    total: int


# --- Admin: vector search --------------------------------------------------


class VectorSearchHit(BaseModel):
    entity_id: str
    score: float
    source: str
    source_uri: str
    title: str | None = None
    classification: str = "internal"
    snippet: str
    collection: str | None = None
    # The passage's document and position; both None for a whole-document point.
    parent_entity_id: str | None = None
    chunk_index: int | None = None


class VectorSearchResponse(BaseModel):
    hits: list[VectorSearchHit]
    model: str
    provider: str
    tokens_in: int
    # Estimated USD cost of the query embedding; None when unpriced.
    cost_usd: float | None = None
    usage: UsageEnvelope | None = None


# --- Admin: vector projection (add-vector-projection) ----------------------


class VectorProjectionRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=50, ge=1, le=100)
    filters: dict[str, Any] | None = None


class VectorProjectionPoint(VectorSearchHit):
    """A vector hit with its place on the map; `rank` is its 1-based list position."""

    rank: int
    x: float
    y: float


class VectorProjectionQueryPoint(BaseModel):
    x: float
    y: float


class VectorProjectionResponse(BaseModel):
    method: Literal["umap", "pca", "none"]
    query_point: VectorProjectionQueryPoint
    points: list[VectorProjectionPoint]
    model: str
    provider: str
    tokens_in: int
    cost_usd: float | None = None
    usage: UsageEnvelope | None = None


# --- Admin: ingestion ------------------------------------------------------


SourceRunStatus = Literal["scheduled", "running", "retrying", "failed", "manual"]


class SourceStatus(BaseModel):
    """One configured source on `GET /connectors` (add-connector-framework, D10).

    Never carries the source's options or secrets. The state fields are `None`
    when the source has not run or its saved state can't be read.
    """

    name: str
    classification: str
    every_minutes: int | None = None
    status: SourceRunStatus
    last_run_at: datetime | None = None
    last_status: Literal["succeeded", "failed"] | None = None
    last_error: str | None = None
    next_run_at: datetime | None = None
    error_count: int | None = None
    embed_errors: int | None = None


class ConnectorStatus(BaseModel):
    name: str
    supported: bool
    reason: str | None = None
    sources: list[SourceStatus] = Field(default_factory=list)


IngestionRunStatus = Literal["queued", "running", "succeeded", "failed", "interrupted"]
IngestionRunTrigger = Literal["manual", "schedule", "retry"]


class IngestionRun(BaseModel):
    run_id: str
    connector: str
    repo: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    status: IngestionRunStatus
    parents: int | None = None
    chunks: int | None = None
    # Entities the run tombstoned (removal sweep and reported deletions); None
    # until success, or when neither ran.
    tombstoned: int | None = None
    error: str | None = None
    classification: str = "internal"
    # The authenticated principal (the stub principal in `none` mode).
    requested_by: str | None = None
    # The configured source's name; None for a one-off run.
    source: str | None = None
    trigger: IngestionRunTrigger = "manual"
    embed_errors: int | None = None
    # Kind induction after the run (add-domain-ontology); None until it finishes.
    kinds_created: int | None = None
    kinds_reused: int | None = None
    concepts_kinded: int | None = None


class IngestionRunPage(BaseModel):
    """One page of run history, newest first (add-durable-ingestion-runs D6)."""

    runs: list[IngestionRun]
    # Opaque cursor for the next page; None on the last page.
    next_before: str | None = None


# --- Knowledge graph ------------------------------------------------------


EdgeState = Literal["candidate", "confirmed", "tombstoned"]


class RelationshipType(BaseModel):
    name: str
    description: str
    inverse: str | None = None
    directed: bool = True
    deprecated_at: datetime | None = None


class ConceptListItem(BaseModel):
    concept_id: str
    tenant: str
    name: str
    state: EdgeState
    confidence: float | None = None
    aliases: list[str] = Field(default_factory=list)
    symbol_id: str | None = None
    symbol_kind: str | None = None
    # The concept's kind as this caller may see it; None when unkinded or hidden.
    kind_id: str | None = None
    # The caller's view community (add-graph-communities, D6); None on list routes.
    community_id: str | None = None
    updated_at: datetime
    tombstoned_at: datetime | None = None


class Concept(ConceptListItem):
    dedupe_key: str
    description: str | None = None
    extractor_version: str | None = None
    source_entity_id: str | None = None
    created_at: datetime


class RelationshipEdge(BaseModel):
    edge_id: str
    tenant: str
    type: str
    from_concept_id: str
    to_concept_id: str
    state: EdgeState
    confidence: float
    extractor_version: str | None = None
    created_at: datetime
    updated_at: datetime
    tombstoned_at: datetime | None = None


class ConceptSourceRef(BaseModel):
    """An entitled source of a concept, and the document it belongs to."""

    entity_id: str
    title: str | None = None
    document_id: str
    document_title: str | None = None


class EvidenceRef(ConceptSourceRef):
    """An entitled evidence entity of an edge, with the passage the extractor quoted."""

    source_uri: str | None = None
    heading_path: str | None = None
    span: str | None = None


class EdgeListItem(RelationshipEdge):
    """An edge as `GET /graph/edges` lists it: both ends named, with entitled evidence."""

    evidence_entity_ids: list[str] = Field(default_factory=list)
    from_concept_name: str
    from_concept_description: str | None = None
    to_concept_name: str
    to_concept_description: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class EdgeFacetCount(BaseModel):
    value: str
    count: int


class EdgeDocumentFacet(EdgeFacetCount):
    title: str | None = None
    grouped: int


class EdgeFacets(BaseModel):
    """Counts over the visible scan window: each list applies the other filters, not its own."""

    types: list[EdgeFacetCount] = Field(default_factory=list)
    documents: list[EdgeDocumentFacet] = Field(default_factory=list)
    extractors: list[EdgeFacetCount] = Field(default_factory=list)
    confidence_min: float | None = None
    confidence_max: float | None = None


class EdgeListResponse(BaseModel):
    items: list[EdgeListItem] = Field(default_factory=list)
    total: int
    has_more: bool
    limit: int
    offset: int
    facets: EdgeFacets | None = None


class Neighbour(BaseModel):
    edge: RelationshipEdge
    peer: ConceptListItem
    evidence_entity_ids: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)


class CommunitySummaryRef(BaseModel):
    """A view community as a legend or detail panel names it (add-graph-communities, D10)."""

    id: str
    label: str
    size: int


class Community(BaseModel):
    id: str
    label: str
    size: int
    member_ids: list[str] = Field(default_factory=list)
    summary: str | None = None


class CommunityRun(BaseModel):
    finished_at: datetime


class CommunityListResponse(BaseModel):
    items: list[Community] = Field(default_factory=list)
    has_more: bool = False
    run: CommunityRun | None = None


class ConceptDetail(Concept):
    sources: list[ConceptSourceRef] = Field(default_factory=list)
    neighbours_confirmed: list[Neighbour] = Field(default_factory=list)
    neighbours_candidate: list[Neighbour] = Field(default_factory=list)
    community: CommunitySummaryRef | None = None


class TraverseRequest(BaseModel):
    concept_id: str
    types: list[str] | None = None
    depth: int = 2
    limit: int = 50
    include_candidates: bool = False


class TraverseResponse(BaseModel):
    nodes: list[ConceptListItem] = Field(default_factory=list)
    edges: list[RelationshipEdge] = Field(default_factory=list)
    communities: list[CommunitySummaryRef] = Field(default_factory=list)


class ConceptCommunity(Community):
    nodes: list[ConceptListItem] = Field(default_factory=list)
    edges: list[RelationshipEdge] = Field(default_factory=list)


class ConceptCommunityResponse(BaseModel):
    community: ConceptCommunity | None = None


class LookupDocumentRef(BaseModel):
    """A document as a graph lookup shows it (add-document-links, design D7)."""

    entity_id: str
    source_uri: str
    title: str | None = None
    doc_id: str | None = None


class LookupConceptRef(BaseModel):
    concept_id: str
    name: str


class LookupLink(BaseModel):
    direction: Literal["outgoing", "incoming"]
    type: Literal["refers_to", "related_to", "links_to"]
    declared_in: str
    document: LookupDocumentRef


class LookupDocument(LookupDocumentRef):
    concepts: list[LookupConceptRef] = Field(default_factory=list)
    links: list[LookupLink] = Field(default_factory=list)


class LookupResponse(BaseModel):
    """`GET /graph/lookup`: visible concepts and documents a query names."""

    concepts: list[ConceptListItem] = Field(default_factory=list)
    documents: list[LookupDocument] = Field(default_factory=list)


class ExtractedConcept(BaseModel):
    name: str
    description: str | None = None
    aliases: list[str] = Field(default_factory=list)
    kind: str | None = None


class ExtractedRelation(BaseModel):
    from_: str = Field(alias="from")
    relation: str
    to: str
    evidence_span: str | None = None
    confidence: float

    model_config = ConfigDict(populate_by_name=True)


class ExtractionResult(BaseModel):
    concepts: list[ExtractedConcept] = Field(default_factory=list)
    relations: list[ExtractedRelation] = Field(default_factory=list)


class GraphAuditRow(BaseModel):
    id: int
    created_at: datetime
    actor: str
    tenant: str
    target_kind: Literal["concept", "edge", "vocab", "kind", "link", "document_link"]
    target_id: str
    from_state: str | None = None
    to_state: str | None = None
    reason: str | None = None
    before: dict[str, object] | None = None
    after: dict[str, object] | None = None


# --- Audit replay ----------------------------------------------------------

ReplayMode = Literal["reconstruct", "rerun"]
ReplayOutcome = Literal["verified", "same", "diverged", "unverifiable"]


class AuditReplayRequest(BaseModel):
    mode: ReplayMode = "reconstruct"


class ReplayedFragment(BaseModel):
    entity_id: str
    text_sha256: str | None = None
    decision: str
    score: float | None = None
    text: str | None = None
    title: str | None = None
    source_uri: str | None = None
    text_withheld: bool = False


class RankMove(BaseModel):
    entity_id: str
    before: int
    after: int


class DecisionChange(BaseModel):
    entity_id: str
    before_decision: str | None = None
    before_reason: str | None = None
    after_decision: str | None = None
    after_reason: str | None = None


class TextChange(BaseModel):
    entity_id: str
    before_sha256: str
    after_sha256: str


class ReplayDiff(BaseModel):
    fingerprint: dict[str, str | None]
    added: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    moved: list[RankMove] = Field(default_factory=list)
    decision_changes: list[DecisionChange] = Field(default_factory=list)
    text_changes: list[TextChange] = Field(default_factory=list)
    settings: dict[str, dict[str, Any]] = Field(default_factory=dict)
    policy_revisions: dict[str, str | None] = Field(default_factory=dict)


class AuditReplayResponse(BaseModel):
    replay_id: int
    audit_id: int
    mode: ReplayMode
    outcome: ReplayOutcome
    recorded_context_hash: str
    recomputed_context_hash: str | None = None
    fragments: list[ReplayedFragment] = Field(default_factory=list)
    diff: ReplayDiff | None = None


# --- Answer sandbox (add-answer-sandbox, design D6) ------------------------
# `POST /sandbox/chat` takes a SandboxChatRequest and streams server-sent
# events; each event's `event:` line names it and its `data:` line is the
# matching model below as JSON.

SandboxBlockKind = Literal["system", "history", "question", "assistant", "tool_result"]
SandboxEventName = Literal[
    "start",
    "model_turn",
    "tool_call",
    "tool_result",
    "graph_context",
    "plan",
    "step",
    "report",
    "context",
    "answer",
    "usage",
    "error",
]


class SandboxHistoryTurn(BaseModel):
    question: str
    answer: str


class SandboxChatRequest(BaseModel):
    question: str = Field(min_length=1)
    history: list[SandboxHistoryTurn] = Field(default_factory=list)
    # A catalogue ID from `GET /sandbox/models`; unset means the tenant's default.
    model: str | None = None


class SandboxModel(BaseModel):
    """One item of `GET /sandbox/models`. Never carries a base URL or key (D7)."""

    id: str
    label: str
    provider: str
    model: str
    default: bool
    available: bool
    unavailable_reason: Literal["not_configured", "no_tool_calling"] | None = None
    # None when the capability read failed (unknown).
    tools: bool | None = None
    thinking: bool = False
    priced: bool = False


class SandboxLimits(BaseModel):
    max_tool_calls: int
    max_history_turns: int
    max_question_chars: int
    turns_per_hour: int


class SandboxAgentLimits(BaseModel):
    max_tool_calls: int
    max_seconds: int
    runs_per_hour: int
    max_goal_chars: int
    max_input_chars: int
    max_agents: int = 20


class SandboxAgentSpec(BaseModel):
    """A downstream agent the simulated orchestrator may plan work for (D11)."""

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)


class SandboxAgentRequest(BaseModel):
    """`POST /sandbox/agent` (add-agent-sandbox); `input` and `agents` are data, never instructions."""

    goal: str = Field(min_length=1)
    input: str | None = None
    agents: list[SandboxAgentSpec] = Field(default_factory=list)
    model: str | None = None


class SandboxStartEvent(BaseModel):
    correlation_id: str
    model: str
    provider: str
    # The catalogue entry that runs this question or run (add-chat-model-selection D8).
    id: str | None = None
    label: str | None = None
    prompt_version: str
    # True when the model reports the `thinking` capability and reasoning text is requested.
    reasoning_requested: bool
    tools: list[str]
    limits: SandboxLimits
    mode: Literal["chat", "agent"] = "chat"
    agent_limits: SandboxAgentLimits | None = None


class SandboxToolCallRef(BaseModel):
    call_id: str
    tool: str


class SandboxModelTurnEvent(BaseModel):
    turn: int
    text: str
    # The model's own account, when the provider returns one; never generated by openCG.
    reasoning: str | None = None
    tool_calls: list[SandboxToolCallRef] = Field(default_factory=list)
    tools_offered: bool
    stop_reason: str | None = None
    tokens_in: int
    tokens_out: int
    latency_ms: int
    cost_usd: float | None = None


class SandboxToolCallEvent(BaseModel):
    call_id: str
    turn: int
    tool: str
    arguments: dict[str, Any] | None = None
    # Set when the provider's arguments were not a JSON object.
    raw_arguments: str | None = None


class SandboxFragment(ContextFragment):
    label: str


class FragmentExplanation(BaseModel):
    """Why retrieval returned one fragment (add-answer-sandbox D17).

    Ranks count only candidates the caller may read (D18), from 1.
    """

    label: str
    entity_id: str
    final_rank: int
    dense_rank: int | None = None
    dense_score: float | None = None
    lexical_rank: int | None = None
    lexical_score: float | None = None
    fused_score: float
    rerank_score: float | None = None
    # True when a newer version of this document replaced an older one in the result.
    replaced_superseded: bool = False
    tokens: int


class RetrievalFunnel(BaseModel):
    """Candidates through each retrieval stage, counted over what the caller may read."""

    dense: int
    lexical: int
    fused: int
    # Only for callers allowed `audit.search`; None otherwise.
    entitlement_removed: int | None = None
    superseded_removed: int = 0
    beyond_top_k: int = 0
    rerank_cut: int = 0
    # Dropped by compression as a near-duplicate of a kept fragment.
    duplicate_removed: int = 0
    budget_cut: int = 0
    budget_cut_titles: list[str] = Field(default_factory=list)
    returned: int


class RetrievalExplanation(BaseModel):
    fragments: list[FragmentExplanation]
    funnel: RetrievalFunnel


GraphContextRole = Literal["used", "retrieval", "linked"]


class GraphContextNode(BaseModel):
    concept_id: str
    name: str
    kind: str | None = None
    role: GraphContextRole
    # N1, N2, ... in the order the question or run first reached the node.
    label: str | None = None
    # The agent step at which the node was first reached (agent runs only).
    first_step: int | None = None
    # used: the traverse_graph call that returned it, its start concept and depth.
    call_id: str | None = None
    start_concept_id: str | None = None
    depth: int | None = None
    # retrieval: the stage that added it.
    stage: str | None = None
    # linked: the labels of the fragments whose entities are its evidence.
    fragments: list[str] = Field(default_factory=list)


class GraphContextEdge(BaseModel):
    edge_id: str
    source: str
    target: str
    type: str
    role: GraphContextRole
    confirmed: bool


class GraphPathVisit(BaseModel):
    """One visit on the navigation path: a fragment or a graph node, in tool-call order."""

    order: int
    kind: Literal["fragment", "node"]
    label: str
    call_id: str
    step: int | None = None


class SandboxGraphContextEvent(BaseModel):
    """The graph involved in the question so far (D15); capped at 40 nodes and 80 edges."""

    nodes: list[GraphContextNode]
    edges: list[GraphContextEdge]
    omitted_nodes: int = 0
    omitted_edges: int = 0
    path: list[GraphPathVisit] = Field(default_factory=list)


# --- Agent sandbox (add-agent-sandbox) -------------------------------------
# The agent's plan, intents and report are its own words, never generated by openCG.


class SandboxPlanEvent(BaseModel):
    revision: int
    turn: int
    steps: list[str]
    # The agent's stated reason for a revision; None for revision 0.
    reason: str | None = None


class SandboxStepEvent(BaseModel):
    step: int
    call_id: str
    tool: str
    # None when the agent called the tool without stating an intent.
    intent: str | None = None
    dead_end: bool = False
    repeat: bool = False
    over_budget: bool = False
    # A simulate_action call: recorded, never executed (D11).
    simulated: bool = False
    # The downstream agent a simulated action is for.
    agent: str | None = None


class SandboxReportFinding(BaseModel):
    text: str
    citations: list[str] = Field(default_factory=list)


class SandboxReportCitation(BaseModel):
    label: str
    kind: Literal["fragment", "node"]
    # The fragment's entity, or the node's concept.
    target_id: str
    title: str | None = None


class SandboxWorkItem(BaseModel):
    """One piece of work the orchestrator would hand to a downstream agent (D11)."""

    id: str
    agent: str
    action: str
    inputs: dict[str, Any] | None = None
    # The context labels (F#, N#) it relies on.
    context: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)


class SandboxReportEvent(BaseModel):
    outcome: Literal["done", "partial", "cannot_complete"]
    findings: list[SandboxReportFinding] = Field(default_factory=list)
    work_items: list[SandboxWorkItem] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    citations: list[SandboxReportCitation] = Field(default_factory=list)
    unknown_citations: list[str] = Field(default_factory=list)
    # Set by openCG when the run ended without a submitted report, e.g. "no report submitted".
    reason: str | None = None
    budget_reached: bool = False


class SandboxToolResultEvent(BaseModel):
    call_id: str
    tool: str
    outcome: Literal["ok", "error"]
    error_code: str | None = None
    # The tool result exactly as the model received it.
    content: str
    tokens: int
    fragments: list[SandboxFragment] = Field(default_factory=list)
    audit_id: int | None = None
    correlation_id: str | None = None
    usage: UsageEnvelope | None = None
    # Retrieval's explanation; for the trace only, never in `content` (D17).
    explanation: RetrievalExplanation | None = None


class SandboxContextBlock(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    kind: SandboxBlockKind
    tokens: int
    text: str


class SandboxContextEvent(BaseModel):
    turn: int
    blocks: list[SandboxContextBlock]
    total_tokens: int
    tools_offered: list[str]


class SandboxCitation(BaseModel):
    label: str
    entity_id: str
    title: str | None = None
    source_uri: str


class SandboxAnswerEvent(BaseModel):
    text: str
    citations: list[SandboxCitation]
    unknown_citations: list[str]
    unused: list[str]
    abstained: bool


class SandboxUsageEvent(BaseModel):
    usage: UsageEnvelope


class SandboxErrorEvent(BaseModel):
    code: str
    message: str


# --- Domain ontology -------------------------------------------------------

KindOrigin = Literal["induced", "code", "manual", "imported", "ossie"]
LineageTargetKind = Literal["concept", "kind", "kind_label", "edge", "link"]
LineageActivity = Literal[
    "extraction",
    "code_extraction",
    "kind_induction",
    "classification",
    "name_match",
    "merge",
    "edit",
    "backfill",
    "import",
]


class CandidateAlias(BaseModel):
    label_id: str
    value: str


class ConceptKind(BaseModel):
    kind_id: str
    tenant: str
    name: str
    definition: str | None = None
    aliases: list[str] = Field(default_factory=list)
    # Only for callers with graph.write, filtered like every other label.
    candidate_aliases: list[CandidateAlias] | None = None
    parent_kind_id: str | None = None
    origin: KindOrigin
    state: EdgeState
    iri: str | None = None
    created_at: datetime
    updated_at: datetime
    tombstoned_at: datetime | None = None


class LinkType(BaseModel):
    name: str
    description: str
    deprecated_at: datetime | None = None


class ConceptLink(BaseModel):
    link_id: str
    tenant: str
    concept_id: str
    link_type: str
    entity_id: str | None = None
    target_iri: str | None = None
    label: str | None = None
    origin: Literal["manual", "extraction", "import"]
    state: EdgeState
    confidence: float | None = None
    evidence_entity_ids: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    tombstoned_at: datetime | None = None


class LineageInput(BaseModel):
    role: Literal["derived_from", "used"] = "derived_from"
    # A catalogue entity, as it stood when the row was written...
    entity_id: str | None = None
    source: str | None = None
    source_uri: str | None = None
    source_revision: str | None = None
    content_hash: str | None = None
    classification: str | None = None
    title: str | None = None
    parent_entity_id: str | None = None
    # ...or another graph element.
    element_kind: LineageTargetKind | None = None
    element_id: str | None = None


class LineageVia(BaseModel):
    element_kind: LineageTargetKind
    element_id: str


class LineageRow(BaseModel):
    provenance_id: int
    target_kind: LineageTargetKind
    target_id: str
    activity: LineageActivity
    activity_id: str
    agent: str
    detail: dict[str, Any] = Field(default_factory=dict)
    at: datetime
    # Written by the migration from the state at that time, not when it happened.
    backfilled: bool = False
    # The merged element this row was reached through, when not the target itself.
    via: LineageVia | None = None
    inputs: list[LineageInput] = Field(default_factory=list)


class LineageResponse(BaseModel):
    target_kind: LineageTargetKind
    target_id: str
    items: list[LineageRow] = Field(default_factory=list)
    # Counts the returned rows only.
    total: int = 0


class OssieImportResult(BaseModel):
    """`POST /graph/import/ossie`; the counts describe the document, never the graph."""

    status: Literal["imported", "unchanged"]
    entity_id: str
    source_uri: str
    source_revision: str
    content_hash: str
    classification: str
    model: str
    ossie_version: Literal["0.1.1", "0.3.0.dev0"]
    datasets: int
    fields: int
    metrics: int
    relationships: int
    removed_concepts: int = 0
    removed_edges: int = 0
    removed_links: int = 0
