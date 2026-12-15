"""Prometheus counters/histograms shared across services.

The standard metric set (see the `observability` capability):
  opencg_requests_total{tool,outcome}
  opencg_stage_latency_seconds{stage}                      histogram
  opencg_tokens_total{stage,model,provider,tenant,direction}
  opencg_cost_usd_total{provider,model,tenant}
  opencg_cost_unpriced_tokens_total{provider,model}
  opencg_provider_errors_total{provider,error_code}
  opencg_audit_writes_total{log,outcome}
  opencg_audit_partitions_created_total
  opencg_audit_partition_errors_total{reason}
  opencg_ingestion_runs_total{connector,status}
  opencg_ingestion_documents_total{connector}
  opencg_ingestion_chunks_total{connector}
  opencg_ingestion_tombstoned_total{connector}
  opencg_ingestion_run_duration_seconds{connector}         histogram
  opencg_ingestion_retries_total{connector}
  opencg_ingestion_run_record_errors_total{op}
  opencg_ingestion_skipped_total{connector,reason}
  opencg_extractor_edges_total{relation,state}
  opencg_extractor_errors_total{reason}
  opencg_kind_induction_total{outcome}
  opencg_kind_assignments_total{mode,outcome}
  opencg_ossie_imports_total{outcome}
  opencg_understanding_errors_total{reason}
  opencg_understanding_ratings_total{tenant,score}
  opencg_auth_failures_total{service,reason}
  opencg_policy_unavailable_total{service,action}
  opencg_retrieval_profile_mismatch_total{tenant}
  opencg_sandbox_turns_total{outcome}
  opencg_sandbox_agent_runs_total{outcome}
  opencg_retrieval_superseded_total{tenant,action}
  opencg_retrieval_coverage_total{tenant,level}
  opencg_structured_routing_total{tenant,outcome}
  opencg_audit_replays_total{mode,outcome}
  opencg_enrichment_events_total{event,outcome}
  opencg_enrichment_jobs_total{job,outcome}
  opencg_enrichment_errors_total{job,reason}
  opencg_enrichment_job_duration_seconds{job}              histogram
  opencg_freshness_transitions_total{to_state}
  opencg_feedback_total{rating,outcome}
  opencg_retrieval_usage_boosted_total{outcome}
  opencg_projection_requests_total{method,outcome}         projector sidecar
  opencg_projection_seconds{method}                        histogram, projector sidecar
  opencg_projection_calls_total{outcome}                   pipeline: ok, empty, unavailable

Multiprocess mode: when `PROMETHEUS_MULTIPROC_DIR` is set (the ingestion
container sets it so one-shot CLI runs are counted), every process writes its
values to memory-mapped files in that directory and `metrics_app` serves the
sum across processes. Only counters and histograms are used, so no gauge
`multiprocess_mode` is needed; a future gauge must declare one.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
    multiprocess,
)
from starlette.requests import Request
from starlette.responses import Response

from opencg_shared import pricing
from opencg_shared.config import INTENT_LABELS

MULTIPROC_ENV = "PROMETHEUS_MULTIPROC_DIR"

REGISTRY = CollectorRegistry()

REQUESTS = Counter(
    "opencg_requests_total",
    "MCP/pipeline requests by tool and outcome (ok, error, rejected).",
    labelnames=("tool", "outcome"),
    registry=REGISTRY,
)
STAGE_LATENCY = Histogram(
    "opencg_stage_latency_seconds",
    "Per-stage latency in seconds.",
    labelnames=("stage",),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
    registry=REGISTRY,
)
TOKENS = Counter(
    "opencg_tokens_total",
    "Token counts per stage/model/provider/tenant/direction.",
    labelnames=("stage", "model", "provider", "tenant", "direction"),
    registry=REGISTRY,
)
COST_USD = Counter(
    "opencg_cost_usd_total",
    "Estimated model cost in USD, from the configured price table.",
    labelnames=("provider", "model", "tenant"),
    registry=REGISTRY,
)
COST_UNPRICED_TOKENS = Counter(
    "opencg_cost_unpriced_tokens_total",
    "Tokens used by (provider, model) pairs with no price entry.",
    labelnames=("provider", "model"),
    registry=REGISTRY,
)
PROVIDER_ERRORS = Counter(
    "opencg_provider_errors_total",
    "Errors emitted by model providers (HTTP status or 'timeout').",
    labelnames=("provider", "error_code"),
    registry=REGISTRY,
)
AUDIT_WRITES = Counter(
    "opencg_audit_writes_total",
    "Audit log writes by log and outcome.",
    labelnames=("log", "outcome"),
    registry=REGISTRY,
)
AUDIT_PARTITIONS_CREATED = Counter(
    "opencg_audit_partitions_created_total",
    "Weekly retrieval audit_log partitions created by scheduled maintenance.",
    registry=REGISTRY,
)
AUDIT_PARTITION_ERRORS = Counter(
    "opencg_audit_partition_errors_total",
    "Retrieval audit_log partition maintenance failures by reason.",
    labelnames=("reason",),
    registry=REGISTRY,
)
INGESTION_RUNS = Counter(
    "opencg_ingestion_runs_total",
    "Ingestion runs by connector and final status.",
    labelnames=("connector", "status"),
    registry=REGISTRY,
)
INGESTION_DOCUMENTS = Counter(
    "opencg_ingestion_documents_total",
    "Documents processed by ingestion runs.",
    labelnames=("connector",),
    registry=REGISTRY,
)
INGESTION_CHUNKS = Counter(
    "opencg_ingestion_chunks_total",
    "Chunks written by ingestion runs.",
    labelnames=("connector",),
    registry=REGISTRY,
)
INGESTION_TOMBSTONED = Counter(
    "opencg_ingestion_tombstoned_total",
    "Entities tombstoned by ingestion runs because their source content was removed.",
    labelnames=("connector",),
    registry=REGISTRY,
)
INGESTION_RUN_DURATION = Histogram(
    "opencg_ingestion_run_duration_seconds",
    "Ingestion run wall-clock duration in seconds.",
    labelnames=("connector",),
    buckets=(1, 5, 15, 30, 60, 120, 300, 600, 1800, 3600),
    registry=REGISTRY,
)
INGESTION_RETRIES = Counter(
    "opencg_ingestion_retries_total",
    "Retries of a failed configured-source run started by the scheduler.",
    labelnames=("connector",),
    registry=REGISTRY,
)
INGESTION_RUN_RECORD_ERRORS = Counter(
    "opencg_ingestion_run_record_errors_total",
    "Failed writes to the ingestion run history, by operation (add, update, recover, prune).",
    labelnames=("op",),
    registry=REGISTRY,
)
INGESTION_SKIPPED = Counter(
    "opencg_ingestion_skipped_total",
    "Source items an ingestion run skipped, by reason.",
    labelnames=("connector", "reason"),
    registry=REGISTRY,
)
AUTH_FAILURES = Counter(
    "opencg_auth_failures_total",
    "Failed authentications by service and reason.",
    labelnames=("service", "reason"),
    registry=REGISTRY,
)
POLICY_UNAVAILABLE = Counter(
    "opencg_policy_unavailable_total",
    "Requests answered 503 policy_unavailable by service and route action.",
    labelnames=("service", "action"),
    registry=REGISTRY,
)
EXTRACTOR_EDGES = Counter(
    "opencg_extractor_edges_total",
    "Relationship edges emitted by extractors.",
    labelnames=("relation", "state"),
    registry=REGISTRY,
)
EXTRACTOR_ERRORS = Counter(
    "opencg_extractor_errors_total",
    "Graph extractor failures by reason.",
    labelnames=("reason",),
    registry=REGISTRY,
)

# Declared document links (add-document-links, design D4). Counters only:
# ingestion runs in Prometheus multiprocess mode.
DOCUMENT_LINK_WRITES = Counter(
    "opencg_document_link_writes_total",
    "Document link imports by outcome (ok, stale, error).",
    labelnames=("outcome",),
    registry=REGISTRY,
)
DOCUMENT_LINKS_CHANGED = Counter(
    "opencg_document_links_changed_total",
    "Declared document links added or removed at ingest.",
    labelnames=("change",),
    registry=REGISTRY,
)
UNDERSTANDING_ERRORS = Counter(
    "opencg_understanding_errors_total",
    "Document understanding failures by reason (timeout, provider, parse).",
    labelnames=("reason",),
    registry=REGISTRY,
)
UNDERSTANDING_RATINGS = Counter(
    "opencg_understanding_ratings_total",
    "Ratings of document understandings, by tenant and score (1-5).",
    labelnames=("tenant", "score"),
    registry=REGISTRY,
)
WRONG_TENANT_HITS = Counter(
    "opencg_wrong_tenant_hits_total",
    "Vector hits whose catalogue row belongs to another tenant than the caller (expected 0).",
    labelnames=("stage",),
    registry=REGISTRY,
)


ENRICHMENT_EVENTS = Counter(
    "opencg_enrichment_events_total",
    "Ingest events published to the enrichment stream, by event and outcome (published, error).",
    labelnames=("event", "outcome"),
    registry=REGISTRY,
)
ENRICHMENT_JOBS = Counter(
    "opencg_enrichment_jobs_total",
    "Enrichment job deliveries by job and outcome (ok, skipped, retry, dead_letter; error for a failed schedule run).",
    labelnames=("job", "outcome"),
    registry=REGISTRY,
)
ENRICHMENT_ERRORS = Counter(
    "opencg_enrichment_errors_total",
    "Enrichment documents that failed for good, by job and reason.",
    labelnames=("job", "reason"),
    registry=REGISTRY,
)
ENRICHMENT_JOB_DURATION = Histogram(
    "opencg_enrichment_job_duration_seconds",
    "Enrichment job handler duration.",
    labelnames=("job",),
    registry=REGISTRY,
)
FRESHNESS_TRANSITIONS = Counter(
    "opencg_freshness_transitions_total",
    "Entities moved between freshness states by the sweep.",
    labelnames=("to_state",),
    registry=REGISTRY,
)

FEEDBACK = Counter(
    "opencg_feedback_total",
    "Feedback submissions by rating and outcome (ok, not_found, not_in_retrieval, invalid, error).",
    labelnames=("rating", "outcome"),
    registry=REGISTRY,
)
USAGE_BOOSTED = Counter(
    "opencg_retrieval_usage_boosted_total",
    "Usage boost, per candidate: boosted or unscored; error once per failed score read.",
    labelnames=("outcome",),
    registry=REGISTRY,
)


KIND_INDUCTION = Counter(
    "opencg_kind_induction_total",
    "Kind induction passes by outcome (ok, skipped, error).",
    labelnames=("outcome",),
    registry=REGISTRY,
)
KIND_ASSIGNMENTS = Counter(
    "opencg_kind_assignments_total",
    "Concept kind assignments by grounding mode and outcome (assigned, rejected).",
    labelnames=("mode", "outcome"),
    registry=REGISTRY,
)
PROJECTION_REQUESTS = Counter(
    "opencg_projection_requests_total",
    "Projector sidecar requests by method (umap, pca, none) and outcome "
    "(ok, invalid, error); the method is empty for invalid.",
    labelnames=("method", "outcome"),
    registry=REGISTRY,
)
PROJECTION_SECONDS = Histogram(
    "opencg_projection_seconds",
    "Projector sidecar time to project one request, by method.",
    labelnames=("method",),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
    registry=REGISTRY,
)
PROJECTION_CALLS = Counter(
    "opencg_projection_calls_total",
    "Pipeline vector projections by outcome (ok, empty, unavailable).",
    labelnames=("outcome",),
    registry=REGISTRY,
)


def record_projection_request(method: str, outcome: str, seconds: float | None = None) -> None:
    PROJECTION_REQUESTS.labels(method=method, outcome=outcome).inc()
    if seconds is not None:
        PROJECTION_SECONDS.labels(method=method).observe(seconds)


def record_projection_call(outcome: str) -> None:
    PROJECTION_CALLS.labels(outcome=outcome).inc()


def record_kind_induction(outcome: str) -> None:
    KIND_INDUCTION.labels(outcome=outcome).inc()


def record_kind_assignment(mode: str, outcome: str, count: int = 1) -> None:
    if count > 0:
        KIND_ASSIGNMENTS.labels(mode=mode, outcome=outcome).inc(count)


COMMUNITY_RUNS = Counter(
    "opencg_community_runs_total",
    "Community detection runs by tenant and outcome (succeeded, skipped, failed).",
    labelnames=("tenant", "outcome"),
    registry=REGISTRY,
)
COMMUNITY_SUMMARIES = Counter(
    "opencg_community_summaries_total",
    "Community summaries by tenant and outcome (generated, reused, skipped, error).",
    labelnames=("tenant", "outcome"),
    registry=REGISTRY,
)


def record_community_run(tenant: str, outcome: str) -> None:
    COMMUNITY_RUNS.labels(tenant=tenant, outcome=outcome).inc()


def record_community_summary(tenant: str, outcome: str, count: int = 1) -> None:
    if count > 0:
        COMMUNITY_SUMMARIES.labels(tenant=tenant, outcome=outcome).inc(count)


OSSIE_IMPORTS = Counter(
    "opencg_ossie_imports_total",
    "Ossie semantic-model imports by outcome (imported, unchanged, rejected, error).",
    labelnames=("outcome",),
    registry=REGISTRY,
)


def record_ossie_import(outcome: str) -> None:
    OSSIE_IMPORTS.labels(outcome=outcome).inc()


PROFILE_MISMATCH = Counter(
    "opencg_retrieval_profile_mismatch_total",
    "Dense hits embedded under a different embedding profile than the query's.",
    labelnames=("tenant",),
    registry=REGISTRY,
)


AUDIT_REPLAYS = Counter(
    "opencg_audit_replays_total",
    "Audit replay calls by mode (reconstruct, rerun) and outcome.",
    labelnames=("mode", "outcome"),
    registry=REGISTRY,
)


SANDBOX_TURNS = Counter(
    "opencg_sandbox_turns_total",
    "Answer sandbox questions by outcome (answered, abstained, error, rate_limited).",
    labelnames=("outcome",),
    registry=REGISTRY,
)


SANDBOX_AGENT_RUNS = Counter(
    "opencg_sandbox_agent_runs_total",
    "Agent sandbox runs by outcome (done, partial, cannot_complete, error, rate_limited).",
    labelnames=("outcome",),
    registry=REGISTRY,
)


def record_audit_replay(mode: str, outcome: str) -> None:
    AUDIT_REPLAYS.labels(mode=mode, outcome=outcome).inc()


COVERAGE = Counter(
    "opencg_retrieval_coverage_total",
    "Retrievals by answerability coverage level (unavailable: the coverage query failed).",
    labelnames=("tenant", "level"),
    registry=REGISTRY,
)


INTENT_CLASSIFICATIONS = Counter(
    "opencg_intent_classifications_total",
    "Intent classifications by label and outcome (classified, rule, skipped_long, "
    "fallback_timeout, fallback_error, fallback_invalid). intent is a configured label, "
    "or none on every fallback and skipped_long.",
    labelnames=("tenant", "intent", "outcome"),
    registry=REGISTRY,
)


def record_sandbox_turn(outcome: str) -> None:
    SANDBOX_TURNS.labels(outcome=outcome).inc()


def record_sandbox_agent_run(outcome: str) -> None:
    SANDBOX_AGENT_RUNS.labels(outcome=outcome).inc()


STRUCTURED_ROUTING = Counter(
    "opencg_structured_routing_total",
    "Triggered structured-data routing by outcome (suggested, forwarded, no_credential, "
    "failed, denied, policy_unavailable).",
    labelnames=("tenant", "outcome"),
    registry=REGISTRY,
)


def record_profile_mismatch(tenant: str, count: int) -> None:
    if count > 0:
        PROFILE_MISMATCH.labels(tenant=tenant).inc(count)


SUPERSEDED = Counter(
    "opencg_retrieval_superseded_total",
    "Retrieval candidates from superseded document versions, excluded or ranked last.",
    labelnames=("tenant", "action"),
    registry=REGISTRY,
)


def record_superseded(tenant: str, action: str, count: int) -> None:
    """`action` is `excluded` (left out) or `demoted` (kept, ranked after current ones)."""
    if count > 0:
        SUPERSEDED.labels(tenant=tenant, action=action).inc(count)


def record_coverage(tenant: str, level: str) -> None:
    COVERAGE.labels(tenant=tenant, level=level).inc()


def record_intent_classification(tenant: str, intent: str | None, outcome: str) -> None:
    """Count one classification. Only a configured label is a label value, so the
    model's raw text can never create a series."""
    label = intent if intent in INTENT_LABELS else "none"
    INTENT_CLASSIFICATIONS.labels(tenant=tenant, intent=label, outcome=outcome).inc()


def record_structured_routing(tenant: str, outcome: str) -> None:
    STRUCTURED_ROUTING.labels(tenant=tenant, outcome=outcome).inc()


def record_request(tool: str, outcome: str) -> None:
    REQUESTS.labels(tool=tool, outcome=outcome).inc()


def observe_stage(stage: str, seconds: float) -> None:
    STAGE_LATENCY.labels(stage=stage).observe(seconds)


@contextmanager
def timed_stage(stage: str) -> Iterator[None]:
    """Observe `opencg_stage_latency_seconds{stage}` around a block."""
    t0 = time.perf_counter()
    try:
        yield
    finally:
        observe_stage(stage, time.perf_counter() - t0)


def record_provider_error(provider: str | None, error_code: str | int) -> None:
    PROVIDER_ERRORS.labels(provider=provider or "n/a", error_code=str(error_code)).inc()


def record_auth_failure(service: str, reason: str) -> None:
    AUTH_FAILURES.labels(service=service, reason=reason).inc()


def record_policy_unavailable(service: str, action: str) -> None:
    POLICY_UNAVAILABLE.labels(service=service, action=action).inc()


def record_document_link_write(outcome: str, *, added: int = 0, removed: int = 0) -> None:
    """One document's link import: its outcome and the links it added and removed."""
    DOCUMENT_LINK_WRITES.labels(outcome=outcome).inc()
    if added:
        DOCUMENT_LINKS_CHANGED.labels(change="added").inc(added)
    if removed:
        DOCUMENT_LINKS_CHANGED.labels(change="removed").inc(removed)


def record_enrichment_event(event: str, outcome: str) -> None:
    ENRICHMENT_EVENTS.labels(event=event, outcome=outcome).inc()


def record_enrichment_job(job: str, outcome: str) -> None:
    ENRICHMENT_JOBS.labels(job=job, outcome=outcome).inc()


def record_enrichment_error(job: str, reason: str) -> None:
    ENRICHMENT_ERRORS.labels(job=job, reason=reason).inc()


def observe_enrichment_job(job: str, seconds: float) -> None:
    ENRICHMENT_JOB_DURATION.labels(job=job).observe(seconds)


def record_freshness_transition(to_state: str, count: int) -> None:
    if count:
        FRESHNESS_TRANSITIONS.labels(to_state=to_state).inc(count)


def record_audit_write(log: str, outcome: str, count: int = 1) -> None:
    AUDIT_WRITES.labels(log=log, outcome=outcome).inc(count)


def record_ingestion_run(
    *,
    connector: str,
    status: str,
    documents: int = 0,
    chunks: int = 0,
    duration_seconds: float | None = None,
    tombstoned: int | None = None,
) -> None:
    INGESTION_RUNS.labels(connector=connector, status=status).inc()
    if documents:
        INGESTION_DOCUMENTS.labels(connector=connector).inc(documents)
    if chunks:
        INGESTION_CHUNKS.labels(connector=connector).inc(chunks)
    if tombstoned:
        INGESTION_TOMBSTONED.labels(connector=connector).inc(tombstoned)
    if duration_seconds is not None:
        INGESTION_RUN_DURATION.labels(connector=connector).observe(duration_seconds)


def record_ingestion_skip(*, connector: str, reason: str, count: int = 1) -> None:
    if count:
        INGESTION_SKIPPED.labels(connector=connector, reason=reason).inc(count)


def record_run_record_error(op: str) -> None:
    INGESTION_RUN_RECORD_ERRORS.labels(op=op).inc()


def record_ingestion_retry(*, connector: str) -> None:
    INGESTION_RETRIES.labels(connector=connector).inc()


def record_stage_tokens(
    *,
    stage: str,
    tenant: str,
    tokens_in: int,
    tokens_out: int,
    model: str | None = None,
    provider: str | None = None,
) -> float | None:
    """Count tokens and their estimated cost.

    Returns the cost in USD, or `None` when the (provider, model) pair has no
    price entry; in that case the tokens go to the unpriced counter instead.
    """
    model_l = model or "n/a"
    provider_l = provider or "n/a"
    if tokens_in:
        TOKENS.labels(
            stage=stage, model=model_l, provider=provider_l, tenant=tenant, direction="in"
        ).inc(tokens_in)
    if tokens_out:
        TOKENS.labels(
            stage=stage, model=model_l, provider=provider_l, tenant=tenant, direction="out"
        ).inc(tokens_out)
    cost = pricing.cost_usd(provider, model, tokens_in, tokens_out)
    if cost is None:
        if tokens_in or tokens_out:
            COST_UNPRICED_TOKENS.labels(provider=provider_l, model=model_l).inc(
                tokens_in + tokens_out
            )
    else:
        COST_USD.labels(provider=provider_l, model=model_l, tenant=tenant).inc(cost)
    return cost


def _registry_for_scrape() -> CollectorRegistry:
    if os.environ.get(MULTIPROC_ENV):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return registry
    return REGISTRY


def render_latest() -> bytes:
    return generate_latest(_registry_for_scrape())


async def metrics_app(request: Request) -> Response:
    return Response(render_latest(), media_type=CONTENT_TYPE_LATEST)
