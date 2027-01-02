"""Config loader. YAML file + OPENCG__SECTION__KEY env overrides."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import string
from datetime import date
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

log = logging.getLogger(__name__)


class IdentityCfg(BaseModel):
    principal: str = "local-dev"
    roles: list[str] = Field(default_factory=lambda: ["admin", "reader"])


class PostgresCfg(BaseModel):
    url: str = "postgresql://opencg:opencg@postgres:5432/opencg"


class QdrantCfg(BaseModel):
    url: str = "http://qdrant:6333"
    collection_prefix: str = "default__"
    vector_size: int = 768
    distance: str = "cosine"


class ValkeyCfg(BaseModel):
    url: str = "redis://valkey:6379/0"


class OllamaCfg(BaseModel):
    base_url: str = "https://ollama.com"
    embedding_model: str = "nomic-embed-text"
    api_key: str | None = None


# --- Providers --------------------------------------------------------------
# The thin MVP had one model caller (embeddings). With add-knowledge-graph
# adding an LLM extractor for non-code chunks, we now have two. A small
# per-capability config block keeps each caller pointable at a different
# host/model/key without growing a full provider abstraction yet.


_LOGGED_LABEL_RESOLUTIONS: set[str] = set()

# The adapters and the capabilities each serves. The pipeline's registry maps every
# pair to a client class; a test keeps the two in step.
ADAPTER_CAPABILITIES: dict[str, frozenset[str]] = {
    "ollama": frozenset({"embeddings", "chat", "intent"}),
    "openai-compatible": frozenset({"embeddings", "chat", "intent"}),
    "rerank-api": frozenset({"rerank"}),
}
DEFAULT_ADAPTERS: dict[str, str] = {
    "embeddings": "ollama",
    "chat": "ollama",
    "intent": "ollama",
    "rerank": "rerank-api",
}


def _is_ollama_cloud(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    return host == "ollama.com" or host.endswith(".ollama.com")


class ProviderEndpoint(BaseModel):
    """One model caller's wire config.

    `provider` is the label every token, cost, error and span record of this
    endpoint carries. `ollama` and `ollama-cloud` both use the Ollama adapter;
    an `ollama` endpoint pointing at ollama.com resolves to `ollama-cloud` so
    local and Cloud calls are counted and priced apart.
    """

    provider: str = "ollama"
    base_url: str
    model: str
    api_key: str | None = None
    # The client that speaks to the endpoint, independent of the label; unset means
    # the capability's default in DEFAULT_ADAPTERS.
    adapter: str | None = None

    @field_validator("adapter", mode="before")
    @classmethod
    def _blank_adapter_is_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _resolve_cloud_label(self) -> ProviderEndpoint:
        if self.provider == "ollama" and _is_ollama_cloud(self.base_url):
            self.provider = "ollama-cloud"
            if self.base_url not in _LOGGED_LABEL_RESOLUTIONS:
                _LOGGED_LABEL_RESOLUTIONS.add(self.base_url)
                log.info(
                    "provider 'ollama' at %s resolved to 'ollama-cloud' for metrics and pricing",
                    self.base_url,
                )
        return self


_CHAT_MODEL_ID = re.compile(r"^[a-z0-9_]+$")
IMPLICIT_CHAT_MODEL_ID = "default"


class ChatModelEntry(ProviderEndpoint):
    """One entry of the sandbox's chat-model catalogue (add-chat-model-selection D1, D2, D6).

    An endpoint plus what the picker needs: a `label`, the `tenants` that may use it
    (unset means every tenant), whether it is the default, and, for adapters that can't
    report them, the model's `capabilities` (for example `[tools]`).
    """

    label: str | None = None
    tenants: list[str] | None = None
    default: bool = False
    capabilities: list[str] | None = None

    def offered_to(self, tenant: str) -> bool:
        return self.tenants is None or tenant in self.tenants

    def display_label(self) -> str:
        return self.label or self.model


class ExtractionCfg(BaseModel):
    """Knobs for the LLM-based text extractor."""

    enabled: bool = True
    min_confidence: float = 0.6
    timeout_seconds: float = 30.0
    chat_qps: float | None = None  # null = unbounded


class ProvidersCfg(BaseModel):
    embeddings: ProviderEndpoint | None = None
    chat: ProviderEndpoint | None = None
    # The cross-encoder behind the rerank stage (add-rerank-and-compression).
    rerank: ProviderEndpoint | None = None
    # The chat model behind intent classification (add-intent-classifier). It never
    # falls back to `chat`: turning the classifier on sends every query here.
    intent: ProviderEndpoint | None = None
    # The answer and agent sandboxes' catalogue of chat models, by ID (add-chat-model-selection).
    # Empty means one implicit `default` entry built from `chat`.
    chat_models: dict[str, ChatModelEntry] = Field(default_factory=dict)
    extraction: ExtractionCfg = Field(default_factory=ExtractionCfg)

    @model_validator(mode="after")
    def _chat_models_are_well_formed(self) -> ProvidersCfg:
        for model_id in self.chat_models:
            if not _CHAT_MODEL_ID.match(model_id):
                raise ValueError(
                    f"providers.chat_models.{model_id}: IDs use lowercase letters, "
                    "digits and underscores only"
                )
        defaults = [(i, e) for i, e in self.chat_models.items() if e.default]
        for n, (first_id, first) in enumerate(defaults):
            for other_id, other in defaults[n + 1 :]:
                overlap = first.tenants is None or other.tenants is None
                if not overlap:
                    overlap = bool(set(first.tenants or ()) & set(other.tenants or ()))
                if overlap:
                    raise ValueError(
                        f"providers.chat_models: {first_id!r} and {other_id!r} are both "
                        "marked default for the same tenant"
                    )
        return self

    @model_validator(mode="after")
    def _adapters_serve_their_capability(self) -> ProvidersCfg:
        for model_id, entry in self.chat_models.items():
            if entry.adapter is not None and "chat" not in ADAPTER_CAPABILITIES.get(
                entry.adapter, frozenset()
            ):
                serving = sorted(a for a, caps in ADAPTER_CAPABILITIES.items() if "chat" in caps)
                raise ValueError(
                    f"providers.chat_models.{model_id}.adapter {entry.adapter!r} can't "
                    f"serve chat; use one of: {', '.join(serving)}"
                )
        for capability in DEFAULT_ADAPTERS:
            endpoint: ProviderEndpoint | None = getattr(self, capability)
            if endpoint is None or endpoint.adapter is None:
                continue
            if capability not in ADAPTER_CAPABILITIES.get(endpoint.adapter, frozenset()):
                serving = sorted(
                    a for a, caps in ADAPTER_CAPABILITIES.items() if capability in caps
                )
                raise ValueError(
                    f"providers.{capability}.adapter {endpoint.adapter!r} can't serve "
                    f"{capability}; use one of: {', '.join(serving)}"
                )
        return self


class RetrievalBasicsCfg(BaseModel):
    """One switch per retrieval fix (improve-retrieval-basics, design D8).

    Each exists so the benchmark can run a fix as its own ablation row; all
    default on. `document_profile` covers the embedded text and the content-derived
    document titles; it is read at ingest time, so changing it needs a re-ingest.
    """

    lexical_chunks_only: bool = True
    english_fts: bool = True
    query_prefix: bool = True
    document_profile: bool = True
    entitle_backfill: bool = True


class RetrievalRerankCfg(BaseModel):
    """The rerank stage (add-rerank-and-compression, design D2-D5). Off until kept."""

    enabled: bool = False
    # The rerank pool is max(top_k, candidates), capped at 200.
    candidates: int = Field(default=20, ge=1, le=200)
    # Each candidate's text is cut to this many characters for scoring only.
    max_chars: int = Field(default=2000, ge=1)
    timeout_seconds: float = Field(default=30.0, gt=0)


class RetrievalCompressionCfg(BaseModel):
    """The compression stage (add-rerank-and-compression, design D7). Off until kept."""

    enabled: bool = False


class RetrievalCoverageCfg(BaseModel):
    """The answerability coverage signal (add-answerability-check, design D4).

    Off by default until its benchmark row is kept. `min_dense_score` assumes
    cosine similarity; null turns the dense test off (for `qdrant.distance: dot`).
    """

    enabled: bool = False
    min_term_coverage: float = Field(default=0.5, ge=0.0, le=1.0)
    min_dense_score: float | None = Field(default=0.5, ge=-1.0, le=1.0)
    max_terms: int = Field(default=32, ge=1, le=64)

    @field_validator("min_dense_score", mode="before")
    @classmethod
    def _null_from_env(cls, value: Any) -> Any:
        # Environment overrides are strings; these spell "turn the dense test off".
        if isinstance(value, str) and value.strip().lower() in ("", "null", "none"):
            return None
        return value


class RetrievalSupersessionCfg(BaseModel):
    """Leave superseded document versions out of retrieval (add-supersession-aware-retrieval).

    Off, retrieval ignores declared versions entirely, for the benchmark's reference row.
    """

    enabled: bool = True


INTENT_LABELS = ("lookup", "conceptual", "code", "relational", "general")


class RetrievalIntentPlanCfg(BaseModel):
    """What one intent label does to retrieval (add-intent-classifier, design D1)."""

    dense: float = Field(default=1.0, ge=0, le=4)
    keyword: float = Field(default=1.0, ge=0, le=4)
    graph_depth: int = Field(default=0, ge=0, le=2)

    @model_validator(mode="after")
    def _a_leg_must_run(self) -> RetrievalIntentPlanCfg:
        if self.dense == 0 and self.keyword == 0:
            raise ValueError("dense and keyword weights can't both be 0")
        return self


class RetrievalIntentRuleCfg(BaseModel):
    """A skip rule: a query matching `pattern` gets `intent` with no model call (D6)."""

    pattern: str
    intent: str

    @field_validator("pattern")
    @classmethod
    def _pattern_compiles(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"invalid pattern {value!r}: {exc}") from exc
        return value

    @field_validator("intent")
    @classmethod
    def _known_intent(cls, value: str) -> str:
        if value not in INTENT_LABELS:
            raise ValueError(f"unknown intent {value!r}; use one of: {', '.join(INTENT_LABELS)}")
        return value


def _default_intent_plans() -> dict[str, RetrievalIntentPlanCfg]:
    return {
        "lookup": RetrievalIntentPlanCfg(dense=0.7, keyword=1.3),
        "conceptual": RetrievalIntentPlanCfg(dense=1.3, keyword=0.7),
        "code": RetrievalIntentPlanCfg(dense=0.8, keyword=1.2),
        "relational": RetrievalIntentPlanCfg(dense=1.0, keyword=1.0, graph_depth=1),
        "general": RetrievalIntentPlanCfg(dense=1.0, keyword=1.0),
    }


class RetrievalIntentCfg(BaseModel):
    """Stage 2, intent classification (add-intent-classifier). Off until its benchmark row is kept."""

    enabled: bool = False
    timeout_seconds: float = Field(default=5.0, gt=0)
    max_query_chars: int = Field(default=2000, ge=1)
    rules: list[RetrievalIntentRuleCfg] = Field(default_factory=list)
    # Source label -> one-line description shown to the classifier (a soft boost, D4).
    sources: dict[str, str] = Field(default_factory=dict)
    source_boost: float = Field(default=1.5, ge=1, le=4)
    plans: dict[str, RetrievalIntentPlanCfg] = Field(default_factory=_default_intent_plans)

    @model_validator(mode="after")
    def _plans_cover_every_label(self) -> RetrievalIntentCfg:
        missing = [label for label in INTENT_LABELS if label not in self.plans]
        extra = [label for label in self.plans if label not in INTENT_LABELS]
        if missing or extra:
            raise ValueError(
                "retrieval.intent.plans needs exactly the labels "
                f"{', '.join(INTENT_LABELS)} (missing: {missing or 'none'}; unknown: {extra or 'none'})"
            )
        return self


class RetrievalUsageBoostCfg(BaseModel):
    """Reorder entitled candidates by their usage score (add-usage-feedback, design D7).

    Off until the benchmark row `usage-boost` is kept.
    """

    enabled: bool = False
    # A score of 1 multiplies a candidate by 1 + weight, a score of 0 by 1 - weight.
    weight: float = Field(default=0.2, ge=0, le=1)


class RetrievalCfg(BaseModel):
    default_top_k: int = 20
    default_token_budget: int = 4000
    tokens_per_char: float = 0.25
    # Hybrid retrieval returns up to top_k x this many candidates so the entitle
    # stage can backfill denied ones (capped at 200).
    entitle_overfetch: int = Field(default=3, ge=1)
    basics: RetrievalBasicsCfg = Field(default_factory=RetrievalBasicsCfg)
    supersession: RetrievalSupersessionCfg = Field(default_factory=RetrievalSupersessionCfg)
    rerank: RetrievalRerankCfg = Field(default_factory=RetrievalRerankCfg)
    compression: RetrievalCompressionCfg = Field(default_factory=RetrievalCompressionCfg)
    usage_boost: RetrievalUsageBoostCfg = Field(default_factory=RetrievalUsageBoostCfg)

    coverage: RetrievalCoverageCfg = Field(default_factory=RetrievalCoverageCfg)
    intent: RetrievalIntentCfg = Field(default_factory=RetrievalIntentCfg)


DEFAULT_ROUTING_CUES = (
    "how many", "how much", "number of", "count", "total", "sum", "average", "median",
    "percentage", "percent", "ratio", "proportion", "trend", "growth", "per month",
    "per quarter", "per year", "monthly", "quarterly", "year over year", "top", "highest",
    "lowest", "largest", "smallest", "maximum", "minimum",
)  # fmt: skip
ROUTING_LEVELS = ("none", "weak", "partial")


def _http_url_with_host(url: str) -> bool:
    if any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in url):
        return False
    try:
        parsed = urlparse(url)
        parsed.port  # noqa: B018 - raises ValueError on a malformed or out-of-range port
    except ValueError:
        return False
    # No user information: httpx would send it as Basic auth in place of the caller's token.
    return (
        parsed.scheme in ("http", "https")
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
    )


class StructuredRoutingCfg(BaseModel):
    """One external structured-data MCP server (add-structured-data-routing, design D2).

    Off by default. `hint` points the agent at the server; `forward` asks it as the
    caller. Requires `retrieval.coverage.enabled`, which supplies the trigger level.
    """

    enabled: bool = False
    mode: Literal["hint", "forward"] = "hint"
    name: str = ""
    description: str = ""
    tool: str = ""
    argument: str = "question"
    url: str = ""
    audience: str = ""
    levels: list[str] = Field(default_factory=lambda: ["none", "weak"])
    cues: list[str] = Field(default_factory=lambda: list(DEFAULT_ROUTING_CUES))
    terms: list[str] = Field(default_factory=list)
    timeout_seconds: float = Field(default=20.0, gt=0, allow_inf_nan=False)
    max_result_chars: int = Field(default=8000, ge=1)

    @field_validator("levels", "cues", "terms", mode="before")
    @classmethod
    def _split_csv(cls, value: Any) -> Any:
        # Environment overrides are strings: a comma-separated list.
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("name", "description", "tool", "argument", "url", "audience", mode="before")
    @classmethod
    def _strip(cls, value: Any) -> Any:
        # The audience test, the OPA resource and the URL checks compare these exactly.
        return value.strip() if isinstance(value, str) else value

    def problems(self, coverage_enabled: bool) -> list[str]:
        """The shape checks that apply when routing is on (design D2), as messages."""
        if not self.enabled:
            return []
        out: list[str] = []
        if not coverage_enabled:
            out.append("routing.structured.enabled needs retrieval.coverage.enabled")
        for key in ("name", "tool", "argument"):
            if not getattr(self, key):
                out.append(f"routing.structured.{key} must be set when routing is enabled")
        bad = [lv for lv in self.levels if lv not in ROUTING_LEVELS]
        if not self.levels or bad:
            out.append(
                f"routing.structured.levels must name one or more of {', '.join(ROUTING_LEVELS)}"
                + (f"; got {', '.join(bad)}" if bad else "")
            )
        if self.mode == "forward":
            if not _http_url_with_host(self.url):
                out.append(
                    "routing.structured.url must be an http or https URL with a host and "
                    "no user information"
                )
            if not self.audience:
                out.append("routing.structured.audience must be set in forward mode")
        return out


class RoutingCfg(BaseModel):
    structured: StructuredRoutingCfg = Field(default_factory=StructuredRoutingCfg)


DOCUMENT_TEMPLATE_FIELDS = ("title", "heading_path", "text")


class EmbeddingProfileCfg(BaseModel):
    """How text is wrapped before it is embedded (design D3).

    `name` and `document_fingerprint` are stored on every vector, so retrieval
    can spot vectors embedded under another profile, or under an edited document
    prefix or template. Change any field and re-ingest every source.
    """

    name: str = "nomic-v1"
    query_prefix: str = "search_query: "
    document_prefix: str = "search_document: "
    document_template: str = "{title}\n{heading_path}\n\n{text}"

    @field_validator("document_template")
    @classmethod
    def _known_fields_only(cls, value: str) -> str:
        """Fail at startup, not mid-ingest: only the three named fields, plain, and `{text}`."""
        try:
            fields = [
                (name, spec, conversion)
                for _, name, spec, conversion in string.Formatter().parse(value)
                if name is not None
            ]
        except ValueError as exc:
            raise ValueError(f"document_template is not a valid template: {exc}") from None
        names = [name for name, _, _ in fields]
        # A conversion or format spec can raise or truncate when ingest fills in the text.
        formatted = sorted({name for name, spec, conversion in fields if spec or conversion})
        if formatted:
            raise ValueError(
                f"document_template fields {formatted} have a conversion or format spec; "
                "write each field plain, such as {text}"
            )
        unknown = sorted({n for n in names if n not in DOCUMENT_TEMPLATE_FIELDS})
        if unknown:
            raise ValueError(
                f"document_template has unknown fields {unknown}; "
                f"allowed: {', '.join('{' + f + '}' for f in DOCUMENT_TEMPLATE_FIELDS)}"
            )
        if "text" not in names:
            raise ValueError("document_template must contain {text}")
        return value

    @property
    def document_fingerprint(self) -> str:
        """A short hash of the document prefix and template, the ingest-side text shape."""
        digest = hashlib.sha256(f"{self.document_prefix}\0{self.document_template}".encode())
        return digest.hexdigest()[:12]


class EmbeddingsCfg(BaseModel):
    profile: EmbeddingProfileCfg = Field(default_factory=EmbeddingProfileCfg)


class AuditPartitionsCfg(BaseModel):
    weeks_ahead: int = Field(default=4, ge=0, le=52)
    check_interval_hours: int = Field(default=24, ge=1)


class AuditCfg(BaseModel):
    retention_days: int = 90
    partitions: AuditPartitionsCfg = Field(default_factory=AuditPartitionsCfg)


class PriceEntry(BaseModel):
    """USD per 1,000 tokens for one (provider, model) pair."""

    provider: str
    model: str
    input_usd_per_1k: float = Field(ge=0)
    output_usd_per_1k: float = Field(ge=0)
    source: str = Field(min_length=1)
    as_of: date


class ObservabilityCfg(BaseModel):
    pricing: list[PriceEntry] = Field(default_factory=list)


class TelemetryCfg(BaseModel):
    otlp_endpoint: str = "http://otel-collector:4318"
    service_namespace: str = "opencg"
    # Send log records to the collector too. Only the observability overlay sets
    # it (OPENCG__TELEMETRY__EXPORT_LOGS): the default collector has no logs pipeline.
    export_logs: bool = False

    @field_validator("export_logs", mode="before")
    @classmethod
    def _switch(cls, value: object) -> object:
        """Exactly the TypeScript services' values: 1/true/yes/on, 0/false/no/off."""
        if isinstance(value, str):
            text = value.strip().lower()
            if text in {"1", "true", "yes", "on"}:
                return True
            if text in {"", "0", "false", "no", "off"}:
                return False
            raise ValueError("must be 1, true, yes, on, 0, false, no or off")
        return value


# Front-matter keys that can't be link keys: `id` and `title` are the document's
# own, and supersession belongs to add-supersession-aware-retrieval (design D10).
RESERVED_LINK_KEYS = frozenset({"id", "title", "supersedes", "superseded_by"})
# Link types a front-matter key may map to; `links_to` is for Markdown links.
FRONT_MATTER_LINK_TYPES = frozenset({"refers_to", "related_to"})


class DocumentLinksCfg(BaseModel):
    """Declared document links imported at ingest (add-document-links, design D11)."""

    enabled: bool = True
    markdown_links: bool = True
    # Front-matter key -> link type. YAML only (no env override for the map).
    front_matter_keys: dict[str, str] = Field(
        default_factory=lambda: {"refers_to": "refers_to", "related": "related_to"}
    )

    @field_validator("front_matter_keys")
    @classmethod
    def _check_keys(cls, value: dict[str, str]) -> dict[str, str]:
        for key, link_type in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("graph.document_links.front_matter_keys: empty key")
            if key in RESERVED_LINK_KEYS:
                raise ValueError(
                    f"graph.document_links.front_matter_keys: {key!r} can't be a link key"
                )
            if link_type not in FRONT_MATTER_LINK_TYPES:
                raise ValueError(
                    f"graph.document_links.front_matter_keys: {key!r} maps to "
                    f"{link_type!r}; use one of {sorted(FRONT_MATTER_LINK_TYPES)}"
                )
        return value


class OntologyCfg(BaseModel):
    """Concept kinds: induction, consolidation and grounding (add-domain-ontology, D13).

    `min_new_concepts` and `max_kinds_per_run` apply per chunk classification.
    Induction also needs `providers.extraction.enabled`.
    """

    induction_enabled: bool = True
    min_new_concepts: int = Field(default=20, ge=1)
    sample_chunks: int = Field(default=40, ge=1)
    sample_tokens: int = Field(default=8000, ge=100)
    max_kinds_per_run: int = Field(default=15, ge=1)
    kind_similarity: float = Field(default=0.85, ge=0.0, le=1.0)
    kinds_per_chunk: int = Field(default=8, ge=0)
    grounding: Literal["annotate", "strict"] = "annotate"


class CommunitySummariesCfg(BaseModel):
    """Optional model-written community summaries (add-graph-communities, D7)."""

    enabled: bool = False
    max_per_run: int = Field(default=50, ge=0)
    max_members_in_prompt: int = Field(default=30, ge=1)


class CommunitiesCfg(BaseModel):
    """Scheduled community detection and its reads (add-graph-communities, D9)."""

    enabled: bool = True
    every_minutes: int = Field(default=360, ge=0)  # 0 turns the schedule off
    resolution: float = Field(default=1.0, gt=0)
    seed: int = 42
    min_size: int = Field(default=3, ge=2)
    max_members: int = Field(default=500, ge=2)
    traverse_community_cap: int = Field(default=4, ge=1)
    list_scan_communities: int = Field(default=20, ge=1)
    summaries: CommunitySummariesCfg = Field(default_factory=CommunitySummariesCfg)


class GraphCfg(BaseModel):
    # Graph lists filter by entitlement in a bounded window of matching rows
    # (add-graph-entitlement, design D7); `total` counts visible rows in it.
    list_scan_limit: int = Field(default=1000, ge=1)
    document_links: DocumentLinksCfg = Field(default_factory=DocumentLinksCfg)
    ontology: OntologyCfg = Field(default_factory=OntologyCfg)
    communities: CommunitiesCfg = Field(default_factory=CommunitiesCfg)


class IngestionGitCfg(BaseModel):
    # Guards for URLs submitted over the HTTP API (admin UI "Run now") and for
    # every run of a configured git source.
    # allowed_hosts: hosts that may resolve to private addresses (internal git).
    # local_roots: directories local repo paths may live under (empty = none).
    allowed_hosts: list[str] = Field(default_factory=list)
    local_roots: list[str] = Field(default_factory=list)

    @field_validator("allowed_hosts", "local_roots", mode="before")
    @classmethod
    def _split_csv(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value


UNDERSTANDING_MAX_WORDS = 100  # the owner's limit (add-document-understanding D3)


class UnderstandingCfg(BaseModel):
    """The model-written understanding of each document (add-document-understanding D10).

    The model and endpoint are `providers.chat`, shared with the text extractor.
    """

    enabled: bool = True
    # Body budget, counted as characters / 4 like the providers' fallback estimate.
    max_input_tokens: int = Field(default=6000, ge=100)
    timeout_seconds: float = Field(default=60.0, gt=0)
    max_words: int = Field(default=UNDERSTANDING_MAX_WORDS, ge=10, le=UNDERSTANDING_MAX_WORDS)


SOURCE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}\Z")
MIN_EVERY_MINUTES = 5
MAX_RETRY_ATTEMPTS = 10
MAX_BACKOFF_SECONDS = 86_400


class SecretRef(BaseModel):
    """Where a source secret lives: an environment variable or a file, never the YAML."""

    model_config = ConfigDict(extra="forbid")

    env: str | None = Field(default=None, min_length=1)
    file: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _exactly_one(self) -> SecretRef:
        if (self.env is None) == (self.file is None):
            raise ValueError("needs exactly one of `env` or `file`")
        return self


class SourceScheduleCfg(BaseModel):
    every_minutes: int


class SourceRetryCfg(BaseModel):
    max_attempts: int = 3
    initial_backoff_seconds: int = 60
    max_backoff_seconds: int = 3600


class IngestionSourceCfg(BaseModel):
    """One configured source (add-connector-framework, design D2).

    `options` are checked by the source's connector when the ingestion service
    starts, because this package can't import the connectors.
    """

    name: str
    connector: str
    classification: str = "internal"
    classification_map: dict[str, str] = Field(default_factory=dict)
    force_text: bool = False
    schedule: SourceScheduleCfg | None = None
    retry: SourceRetryCfg = Field(default_factory=SourceRetryCfg)
    secrets: dict[str, SecretRef] = Field(default_factory=dict)
    options: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _no_literal_secrets(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("secrets"), dict):
            for key, ref in data["secrets"].items():
                if not isinstance(ref, dict | SecretRef):
                    raise ValueError(
                        f"source {data.get('name')!r}: secrets.{key} must be "
                        "{env: VAR} or {file: PATH}, not a literal value"
                    )
        return data

    @model_validator(mode="after")
    def _check(self) -> IngestionSourceCfg:
        from opencg_shared.authz import is_valid_classification

        def fail(field: str, problem: str) -> ValueError:
            return ValueError(f"source {self.name!r}: {field}: {problem}")

        if not SOURCE_NAME_RE.match(self.name):
            raise fail("name", "use lowercase letters, digits and hyphens (at most 63)")
        if not is_valid_classification(self.classification):
            raise fail("classification", "must be public, internal or confidential:<domain>")
        for key, value in self.classification_map.items():
            if not is_valid_classification(value):
                raise fail(
                    f"classification_map.{key}", "must be public, internal or confidential:<domain>"
                )
        if self.schedule is not None and self.schedule.every_minutes < MIN_EVERY_MINUTES:
            raise fail("schedule.every_minutes", f"must be at least {MIN_EVERY_MINUTES}")
        retry = self.retry
        if not 1 <= retry.max_attempts <= MAX_RETRY_ATTEMPTS:
            raise fail("retry.max_attempts", f"must be between 1 and {MAX_RETRY_ATTEMPTS}")
        if retry.initial_backoff_seconds < 1:
            raise fail("retry.initial_backoff_seconds", "must be at least 1")
        if not retry.initial_backoff_seconds <= retry.max_backoff_seconds <= MAX_BACKOFF_SECONDS:
            raise fail(
                "retry.max_backoff_seconds",
                f"must be between initial_backoff_seconds and {MAX_BACKOFF_SECONDS}",
            )
        return self


class IngestionSchedulerCfg(BaseModel):
    enabled: bool = True


class IngestionRunsCfg(BaseModel):
    """Run history kept in Postgres (add-durable-ingestion-runs D5)."""

    retention_days: int = Field(default=90, ge=1, le=3650)


class IngestionCfg(BaseModel):
    git: IngestionGitCfg = Field(default_factory=IngestionGitCfg)
    understanding: UnderstandingCfg = Field(default_factory=UnderstandingCfg)
    scheduler: IngestionSchedulerCfg = Field(default_factory=IngestionSchedulerCfg)
    runs: IngestionRunsCfg = Field(default_factory=IngestionRunsCfg)
    sources: list[IngestionSourceCfg] = Field(default_factory=list)

    @field_validator("sources")
    @classmethod
    def _unique_names(cls, sources: list[IngestionSourceCfg]) -> list[IngestionSourceCfg]:
        seen: set[str] = set()
        for source in sources:
            if source.name in seen:
                raise ValueError(f"source {source.name!r}: name: used by more than one source")
            seen.add(source.name)
        return sources


_TENANT_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


class TenancyCfg(BaseModel):
    """The tenants this deployment serves. Empty means "just `tenant`" (see openCGConfig)."""

    tenants: list[str] = Field(default_factory=list)

    @field_validator("tenants", mode="before")
    @classmethod
    def _split(cls, value: Any) -> Any:
        # `OPENCG__TENANCY__TENANTS=acme` arrives as a bare string with no comma.
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    @field_validator("tenants")
    @classmethod
    def _names(cls, tenants: list[str]) -> list[str]:
        for name in tenants:
            if not _TENANT_NAME.match(name):
                raise ValueError(f"tenant {name!r}: must match {_TENANT_NAME.pattern}")
        if len(set(tenants)) != len(tenants):
            raise ValueError("tenants: duplicate name")
        return tenants


class EnrichmentStreamCfg(BaseModel):
    visibility_timeout_seconds: int = Field(default=300, ge=1)
    max_attempts: int = Field(default=3, ge=1)


class EnrichmentFreshnessCfg(BaseModel):
    interval_minutes: int = Field(default=60, ge=1)
    stale_after_days: int = Field(default=30, ge=1)
    # Source name -> days; overrides `stale_after_days` for that source.
    per_source: dict[str, int] = Field(default_factory=dict)

    @field_validator("per_source")
    @classmethod
    def _positive_days(cls, value: dict[str, int]) -> dict[str, int]:
        for source, days in value.items():
            if days < 1:
                raise ValueError(f"enrichment.freshness.per_source.{source}: days must be >= 1")
        return value


class EnrichmentInferenceCfg(BaseModel):
    enabled: bool = False  # spends tokens: off until the owner turns it on
    interval_hours: int = Field(default=24, ge=1)
    recent_hours: int = Field(default=48, ge=1)
    max_documents_per_run: int = Field(default=200, ge=1)
    max_concepts: int = Field(default=40, ge=2)
    timeout_seconds: int = Field(default=60, ge=1)


class EnrichmentCfg(BaseModel):
    """Background enrichment worker (add-background-enrichment, design D9)."""

    enabled: bool = True
    stream: EnrichmentStreamCfg = Field(default_factory=EnrichmentStreamCfg)
    freshness: EnrichmentFreshnessCfg = Field(default_factory=EnrichmentFreshnessCfg)
    inference: EnrichmentInferenceCfg = Field(default_factory=EnrichmentInferenceCfg)


class UsageFeedbackCfg(BaseModel):
    # A rating must describe a retrieval this recent (hours).
    max_age_hours: int = Field(default=168, ge=1)


class UsageScoreCfg(BaseModel):
    interval_minutes: int = Field(default=15, ge=1)
    window_days: int = Field(default=90, ge=1)
    # Distinct raters an entity needs before it gets a score.
    min_raters: int = Field(default=3, ge=1)


class UsageCfg(BaseModel):
    """User feedback and the usage score (add-usage-feedback, design D8)."""

    feedback: UsageFeedbackCfg = Field(default_factory=UsageFeedbackCfg)
    score: UsageScoreCfg = Field(default_factory=UsageScoreCfg)


class ProjectorCfg(BaseModel):
    """The projector sidecar the pipeline calls for the `/vectors` map (add-vector-projection)."""

    url: str = "http://projector:8000"
    timeout_s: float = Field(default=10.0, gt=0)


class SandboxCfg(BaseModel):
    """The admin UI's answer sandbox, `POST /sandbox/chat` (add-answer-sandbox D8), and
    its agent, `POST /sandbox/agent` (add-agent-sandbox).

    On by default; it still answers 503 `sandbox_unavailable` when no chat
    provider is configured.
    """

    enabled: bool = True
    turns_per_hour: int = Field(default=30, ge=1)
    max_tool_calls: int = Field(default=4, ge=1, le=16)
    max_history_turns: int = Field(default=6, ge=0)
    max_question_chars: int = Field(default=2000, ge=1)
    max_history_chars: int = Field(default=20000, ge=0)
    # The agent, `POST /sandbox/agent` (add-agent-sandbox D4, D8).
    agent_runs_per_hour: int = Field(default=10, ge=1)
    agent_max_tool_calls: int = Field(default=12, ge=1, le=24)
    agent_max_seconds: int = Field(default=180, ge=1)
    max_goal_chars: int = Field(default=1000, ge=1)
    max_input_chars: int = Field(default=20000, ge=0)
    max_agents: int = Field(default=20, ge=0)


class openCGConfig(BaseModel):
    tenant: str = "default"
    tenancy: TenancyCfg = Field(default_factory=TenancyCfg)
    identity: IdentityCfg = Field(default_factory=IdentityCfg)
    postgres: PostgresCfg = Field(default_factory=PostgresCfg)
    qdrant: QdrantCfg = Field(default_factory=QdrantCfg)
    valkey: ValkeyCfg = Field(default_factory=ValkeyCfg)
    ollama: OllamaCfg = Field(default_factory=OllamaCfg)
    providers: ProvidersCfg = Field(default_factory=ProvidersCfg)
    retrieval: RetrievalCfg = Field(default_factory=RetrievalCfg)
    routing: RoutingCfg = Field(default_factory=RoutingCfg)
    embeddings: EmbeddingsCfg = Field(default_factory=EmbeddingsCfg)
    audit: AuditCfg = Field(default_factory=AuditCfg)
    telemetry: TelemetryCfg = Field(default_factory=TelemetryCfg)
    observability: ObservabilityCfg = Field(default_factory=ObservabilityCfg)
    ingestion: IngestionCfg = Field(default_factory=IngestionCfg)
    projector: ProjectorCfg = Field(default_factory=ProjectorCfg)
    sandbox: SandboxCfg = Field(default_factory=SandboxCfg)
    graph: GraphCfg = Field(default_factory=GraphCfg)
    enrichment: EnrichmentCfg = Field(default_factory=EnrichmentCfg)
    usage: UsageCfg = Field(default_factory=UsageCfg)

    @model_validator(mode="after")
    def _deployment_tenant_is_listed(self) -> openCGConfig:
        if not _TENANT_NAME.match(self.tenant):
            raise ValueError(f"tenant {self.tenant!r}: must match {_TENANT_NAME.pattern}")
        if not self.tenancy.tenants:
            self.tenancy.tenants = [self.tenant]
        elif self.tenant not in self.tenancy.tenants:
            raise ValueError(f"tenancy.tenants: must include the deployment tenant {self.tenant!r}")
        return self

    @model_validator(mode="after")
    def _rerank_needs_an_endpoint(self) -> openCGConfig:
        if self.retrieval.rerank.enabled and self.providers.rerank is None:
            raise ValueError("retrieval.rerank.enabled is true but providers.rerank is not set")
        return self

    def for_tenant(self, tenant: str) -> openCGConfig:
        """A copy of this config acting for `tenant`, which must be one of `tenancy.tenants`."""
        if tenant not in self.tenancy.tenants:
            raise ValueError(f"tenant {tenant!r} is not in tenancy.tenants {self.tenancy.tenants}")
        return self.model_copy(update={"tenant": tenant})

    def embeddings_endpoint(self) -> ProviderEndpoint:
        """The endpoint embedding clients use, with its adapter resolved.

        While `providers.embeddings.adapter` is unset, wire settings come from the
        legacy `ollama` block, which existing deployments (and `.env.example`)
        override through `OPENCG__OLLAMA__*`; the label comes from
        `providers.embeddings.provider`, and an ollama.com base URL resolves to
        `ollama-cloud`. Once `adapter` is set, `providers.embeddings` is used alone.
        """
        configured = self.providers.embeddings
        if configured is not None and configured.adapter is not None:
            return configured.model_copy()
        return ProviderEndpoint(
            provider=configured.provider if configured else "ollama",
            base_url=self.ollama.base_url,
            model=self.ollama.embedding_model,
            api_key=self.ollama.api_key,
            adapter=DEFAULT_ADAPTERS["embeddings"],
        )

    def endpoint_for(self, capability: str) -> ProviderEndpoint | None:
        """The resolved endpoint for `embeddings`, `chat`, `intent` or `rerank`, adapter filled in."""
        if capability == "embeddings":
            return self.embeddings_endpoint()
        configured: ProviderEndpoint | None = getattr(self.providers, capability)
        if configured is None:
            return None
        return configured.model_copy(
            update={"adapter": configured.adapter or DEFAULT_ADAPTERS[capability]}
        )

    @model_validator(mode="after")
    def _routing_needs_its_settings(self) -> openCGConfig:
        problems = self.routing.structured.problems(self.retrieval.coverage.enabled)
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def model_post_init(self, _ctx: Any) -> None:
        # Back-compat: if `providers.embeddings` is unset, derive it from
        # the legacy `ollama` block so existing deployments don't need a
        # config rewrite. The reverse — populating `providers` THEN reading
        # `ollama` — is also fine because `ollama` keeps its own fields.
        if self.providers.embeddings is None:
            self.providers.embeddings = ProviderEndpoint(
                provider="ollama",
                base_url=self.ollama.base_url,
                model=self.ollama.embedding_model,
                api_key=self.ollama.api_key,
            )
        # `providers.chat` is deliberately NOT defaulted: no chat model is
        # guessed. Chat features are skipped until a block is configured.

    def warn_if_chat_unset(self, logger: logging.Logger) -> None:
        """Log the start-up warning for a config with no `providers.chat`."""
        if self.providers.chat is None:
            logger.warning(
                "no `providers.chat` configured; graph extraction and document "
                "understanding are off. Add a `providers.chat` block (see opencg.yaml)."
            )


_ENV_PREFIX = "OPENCG__"


def _apply_env_overrides(data: dict[str, Any]) -> dict[str, Any]:
    """Apply OPENCG__SECTION__KEY env vars onto a nested dict."""
    for key, value in os.environ.items():
        if not key.startswith(_ENV_PREFIX):
            continue
        path = [seg.lower() for seg in key[len(_ENV_PREFIX) :].split("__")]
        cur = data
        for seg in path[:-1]:
            cur = cur.setdefault(seg, {})
            if not isinstance(cur, dict):
                # Conflict: a leaf value where a section is expected. Skip.
                break
        else:
            leaf = path[-1]
            # Comma-separated list support for roles[].
            if "," in value and leaf == "roles":
                cur[leaf] = [v.strip() for v in value.split(",") if v.strip()]
            else:
                cur[leaf] = value
    return data


def _order_chat_models(data: dict[str, Any], file_ids: list[str]) -> None:
    """Fix `providers.chat_models` order: file entries in file order, then env-only by ID.

    Environment variables carry no order, so entries that exist only there are sorted by
    ID after the file's (add-chat-model-selection D2).
    """
    models = (data.get("providers") or {}).get("chat_models")
    if not isinstance(models, dict):
        return
    from_file = [i for i in file_ids if i in models]
    rest = sorted(i for i in models if i not in from_file)
    data["providers"]["chat_models"] = {i: models[i] for i in [*from_file, *rest]}


def load_config(path: str | Path | None = None) -> openCGConfig:
    """Load YAML (if present) then layer env-var overrides on top."""
    raw: dict[str, Any] = {}
    if path is None:
        path = os.environ.get("OPENCG_CONFIG", "opencg.yaml")
    p = Path(path)
    if p.is_file():
        raw = yaml.safe_load(p.read_text()) or {}
    file_ids = list((raw.get("providers") or {}).get("chat_models") or {})
    raw = _apply_env_overrides(raw)
    _order_chat_models(raw, file_ids)
    return openCGConfig.model_validate(raw)
