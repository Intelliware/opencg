"""Config loader. YAML file + OPENCG__SECTION__KEY env overrides."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import string
from datetime import date
from pathlib import Path
from typing import Any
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


class ExtractionCfg(BaseModel):
    """Knobs for the LLM-based text extractor."""

    enabled: bool = True
    min_confidence: float = 0.6
    timeout_seconds: float = 30.0
    chat_qps: float | None = None  # null = unbounded


class ProvidersCfg(BaseModel):
    embeddings: ProviderEndpoint | None = None
    chat: ProviderEndpoint | None = None
    extraction: ExtractionCfg = Field(default_factory=ExtractionCfg)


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


class RetrievalCfg(BaseModel):
    default_top_k: int = 20
    default_token_budget: int = 4000
    tokens_per_char: float = 0.25
    # Hybrid retrieval returns up to top_k x this many candidates so the entitle
    # stage can backfill denied ones (capped at 200).
    entitle_overfetch: int = Field(default=3, ge=1)
    basics: RetrievalBasicsCfg = Field(default_factory=RetrievalBasicsCfg)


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


class AuditCfg(BaseModel):
    retention_days: int = 90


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


class IngestionCfg(BaseModel):
    git: IngestionGitCfg = Field(default_factory=IngestionGitCfg)
    scheduler: IngestionSchedulerCfg = Field(default_factory=IngestionSchedulerCfg)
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


class openCGConfig(BaseModel):
    tenant: str = "default"
    identity: IdentityCfg = Field(default_factory=IdentityCfg)
    postgres: PostgresCfg = Field(default_factory=PostgresCfg)
    qdrant: QdrantCfg = Field(default_factory=QdrantCfg)
    valkey: ValkeyCfg = Field(default_factory=ValkeyCfg)
    ollama: OllamaCfg = Field(default_factory=OllamaCfg)
    providers: ProvidersCfg = Field(default_factory=ProvidersCfg)
    retrieval: RetrievalCfg = Field(default_factory=RetrievalCfg)
    embeddings: EmbeddingsCfg = Field(default_factory=EmbeddingsCfg)
    audit: AuditCfg = Field(default_factory=AuditCfg)
    telemetry: TelemetryCfg = Field(default_factory=TelemetryCfg)
    observability: ObservabilityCfg = Field(default_factory=ObservabilityCfg)
    ingestion: IngestionCfg = Field(default_factory=IngestionCfg)

    def embeddings_endpoint(self) -> ProviderEndpoint:
        """The endpoint embedding clients use.

        Wire settings come from the legacy `ollama` block, which existing
        deployments (and `.env.example`) override through `OPENCG__OLLAMA__*`;
        the label comes from `providers.embeddings.provider`, and an ollama.com
        base URL resolves to `ollama-cloud`.
        """
        label = self.providers.embeddings.provider if self.providers.embeddings else "ollama"
        return ProviderEndpoint(
            provider=label,
            base_url=self.ollama.base_url,
            model=self.ollama.embedding_model,
            api_key=self.ollama.api_key,
        )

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


def load_config(path: str | Path | None = None) -> openCGConfig:
    """Load YAML (if present) then layer env-var overrides on top."""
    raw: dict[str, Any] = {}
    if path is None:
        path = os.environ.get("OPENCG_CONFIG", "opencg.yaml")
    p = Path(path)
    if p.is_file():
        raw = yaml.safe_load(p.read_text()) or {}
    raw = _apply_env_overrides(raw)
    return openCGConfig.model_validate(raw)
