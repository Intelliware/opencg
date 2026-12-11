"""One run of one source through the connector framework (add-connector-framework, D7).

`run_source` is the only place a connector is driven. It resolves the run's
secrets, reads the source's saved cursor, lists and fetches in a worker thread,
hands the documents to `ingest_documents`, tombstones the deletions the
connector reported, and saves the source's state. One-off runs (`POST /run/git`,
`opencg-ingest git`) pass `transient=True` and keep no state.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from opencg_pipeline.security import insert_access_row, write_access_row
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared.config import IngestionSourceCfg, openCGConfig
from opencg_shared.metrics import record_ingestion_run, record_ingestion_skip
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from opencg_ingestion.connectors.base import (
    ChangeSet,
    ChunkPlan,
    Connector,
    Document,
    Secrets,
    stable_entity_id,
    valid_prefix,
)
from opencg_ingestion.connectors.registry import connector_class
from opencg_ingestion.pipeline_runner import IngestionSummary, ingest_documents
from opencg_ingestion.source_state import SourceState, SourceStateStore
from opencg_ingestion.sources import (
    redact,
    redactions,
    resolve_classification,
    resolve_secrets,
    settings_fingerprint,
)

log = logging.getLogger(__name__)

SERVICE = "ingestion"
ONE_OFF_NAME = "one-off"


@dataclass(frozen=True)
class RunActor:
    """Who a run acts for, as written on its access-audit rows."""

    principal: str
    roles: tuple[str, ...] = ()
    auth_method: str = "cli"


CLI_ACTOR = RunActor("opencg-ingest", (), "cli")
SCHEDULER_ACTOR = RunActor("opencg-scheduler", (), "scheduler")


class SourceRunError(RuntimeError):
    """A run failed; the message is redacted and the original is not chained."""


class ConnectorContractError(RuntimeError):
    """A connector broke the interface (a bad prefix or document)."""


def one_off_git_source(repo_url: str, classification: str = "internal") -> IngestionSourceCfg:
    return IngestionSourceCfg(
        name=ONE_OFF_NAME,
        connector="git",
        classification=classification,
        options={"repo_url": repo_url},
    )


@dataclass
class _Collected:
    documents: list[Document]
    plans: dict[str, ChunkPlan]
    change_set: ChangeSet
    deleted: list[str]
    # Items skipped for an unmapped classification key; any earlier copy is withdrawn.
    unmapped: list[str]
    skipped: Counter
    # A changed item was not ingested for a reason that may pass: keep the cursor.
    held: bool


def _collect(
    connector_cls: type[Connector],
    source: IngestionSourceCfg,
    cfg: openCGConfig,
    secrets: Secrets,
    cursor: str | None,
    transient: bool,
    replacements: dict[str, str],
) -> _Collected:
    """List and fetch with the connector open. Runs in a worker thread."""
    name = connector_cls.name
    with connector_cls(source, cfg=cfg, secrets=secrets, transient=transient) as connector:
        prefix = connector.uri_prefix
        if not valid_prefix(name, prefix):
            raise ConnectorContractError(
                f"connector {name!r} declares the URI prefix {prefix!r}, which names nothing"
            )
        change_set = connector.list_changes(cursor)
        changed_uris = {ref.uri for ref in change_set.changed}
        deleted = [uri for uri in dict.fromkeys(change_set.deleted) if uri not in changed_uris]
        outside = [uri for uri in deleted if not uri.startswith(prefix)]
        if outside:
            raise ConnectorContractError(
                f"connector {name!r} reported {len(outside)} deletion(s) outside {prefix!r}"
            )

        documents: list[Document] = []
        plans: dict[str, ChunkPlan] = {}
        skipped: Counter = Counter()
        held = False
        unmapped: list[str] = []
        seen: set[str] = set()
        for ref in change_set.changed:
            if ref.uri in seen:
                continue
            seen.add(ref.uri)
            if not ref.uri.startswith(prefix):
                log.warning("skip %s: outside the source's prefix %s", ref.uri, prefix)
                skipped["outside_prefix"] += 1
                held = True
                continue
            try:
                document = connector.fetch(ref)
            except Exception as exc:
                log.warning("skip %s: fetch failed: %s", ref.uri, redact(str(exc), replacements))
                skipped["fetch_error"] += 1
                held = True
                continue
            if document is None:
                skipped["unsupported"] += 1
                continue
            if (
                document.source_uri != ref.uri
                or document.source != name
                or document.entity_id != stable_entity_id(cfg.tenant, ref.uri)
            ):
                raise ConnectorContractError(
                    f"connector {name!r} returned a document for {ref.uri} that breaks the "
                    "fetch rules (source_uri, source or entity_id)"
                )
            meta = connector.metadata(document)
            document.metadata = {**document.metadata, **meta.attributes}
            classification = resolve_classification(source, meta.classification_key)
            if classification is None:
                log.warning(
                    "skip %s: classification key %r is not in the source's classification_map",
                    ref.uri,
                    meta.classification_key,
                )
                skipped["unmapped_classification"] += 1
                unmapped.append(ref.uri)
                continue
            document.classification = classification
            plans[document.source_uri] = connector.chunk(document)
            documents.append(document)
    return _Collected(documents, plans, change_set, deleted, unmapped, skipped, held)


def _access_row(
    *, cfg: openCGConfig, actor: RunActor, run_id: str, action: str, resource: str, reason: str
) -> dict[str, Any]:
    return {
        "correlation_id": run_id,
        "service": SERVICE,
        "principal": actor.principal,
        "roles": list(actor.roles),
        "tenant": cfg.tenant,
        "auth_method": actor.auth_method,
        "action": action,
        "resource": resource,
        "decision": "allow",
        "reason": reason,
        # No OPA decision is made per run or per entity (design D6, D9).
        "policy_package": None,
        "policy_revision": None,
    }


async def _tombstone_uris(
    catalog: CatalogStore,
    cfg: openCGConfig,
    uris: list[str],
    actor: RunActor,
    run_id: str,
    reason: str,
) -> int:
    """Tombstone each URI's live chunks, then its document (design D6)."""
    tenant = cfg.tenant
    count = 0
    for uri in uris:
        parent = stable_entity_id(tenant, uri)
        targets = await catalog.live_child_ids(tenant=tenant, parent_entity_id=parent)
        if parent in await catalog.live_entity_ids(tenant=tenant, entity_ids=[parent]):
            targets.append(parent)
        for entity_id in targets:
            row = _access_row(
                cfg=cfg,
                actor=actor,
                run_id=run_id,
                action="entity.tombstone",
                resource=entity_id,
                reason=reason,
            )

            async def audit(conn: Any, row: dict[str, Any] = row) -> None:
                await insert_access_row(conn, row)

            if await catalog.tombstone(tenant=tenant, entity_id=entity_id, on_conn=audit):
                count += 1
    return count


async def run_source(
    source: IngestionSourceCfg,
    cfg: openCGConfig,
    *,
    transient: bool = False,
    run_id: str | None = None,
    actor: RunActor = CLI_ACTOR,
    use_cursor: bool = True,
    max_documents: int | None = None,
    max_chunks: int | None = None,
) -> IngestionSummary:
    """Run one source once. Raises on failure (redacted as `SourceRunError` when needed)."""
    run_id = run_id or f"ingest-{uuid.uuid4()}"
    connector_cls = connector_class(source.connector)
    name = connector_cls.name
    label = name if transient else f"source {source.name!r}"
    tracer = trace.get_tracer("opencg-ingestion")
    started = time.perf_counter()
    replacements = {} if transient else redactions(None, connector_cls, source)
    # A configured source's errors, or any run's with secrets, are re-raised redacted.
    redact_errors = not transient
    catalog: CatalogStore | None = None
    store: SourceStateStore | None = None
    state: SourceState | None = None
    failure: str | None = None

    with tracer.start_as_current_span(
        "ingestion.run", record_exception=False, set_status_on_exception=False
    ) as span:
        span.set_attribute("correlation_id", run_id)
        span.set_attribute("connector", name)
        if not transient:
            span.set_attribute("source", source.name)
        try:
            if not transient:
                catalog = CatalogStore(cfg.postgres.url)
                await catalog.connect()
                # Assigned only once loaded: a failed load must not overwrite saved state.
                loading = SourceStateStore(catalog._require_pool())
                state = await loading.load(cfg.tenant, source.name)
                store = loading
                await write_access_row(
                    catalog._require_pool(),
                    _access_row(
                        cfg=cfg,
                        actor=actor,
                        run_id=run_id,
                        action="ingestion.run",
                        resource=source.name,
                        reason="scheduled" if actor.auth_method == "scheduler" else "cli",
                    ),
                )
            secrets = resolve_secrets(source)
            redact_errors = redact_errors or bool(secrets)
            replacements = redactions(
                secrets, None if transient else connector_cls, None if transient else source
            )
            fingerprint = settings_fingerprint(source, cfg)
            cursor = None
            if state is not None and use_cursor and state.settings_fingerprint == fingerprint:
                cursor = state.cursor

            collected = await asyncio.to_thread(
                _collect, connector_cls, source, cfg, secrets, cursor, transient, replacements
            )
            if collected.documents:
                plans = collected.plans
                summary = await ingest_documents(
                    collected.documents,
                    cfg=cfg,
                    max_documents=max_documents,
                    max_chunks=max_chunks,
                    run_id=run_id,
                    classification=source.classification,
                    connector=name,
                    chunk_plan=lambda document: plans[document.source_uri],
                    tracer=tracer,
                    run_span=span,
                )
            else:
                summary = IngestionSummary(
                    parents=0, chunks=0, document_limit=max_documents, chunk_limit=max_chunks
                )
                span.set_attribute("documents", 0)
                span.set_attribute("chunks", 0)
                span.set_attribute("embed_errors", 0)

            tombstoned = None
            if collected.deleted or collected.unmapped:
                if catalog is None:
                    catalog = CatalogStore(cfg.postgres.url)
                    await catalog.connect()
                tombstoned = await _tombstone_uris(
                    catalog, cfg, collected.deleted, actor, run_id, "source_deleted"
                )
                # A copy ingested before the map existed must not stay live at its old label.
                tombstoned += await _tombstone_uris(
                    catalog, cfg, collected.unmapped, actor, run_id, "unmapped_classification"
                )
            change_set = collected.change_set
            summary = replace(
                summary,
                skipped=sum(collected.skipped.values()),
                tombstoned=tombstoned,
                unchanged=not change_set.changed and not change_set.deleted,
            )
            advance = (
                not collected.held
                and not summary.documents_truncated
                and not summary.chunks_truncated
                and summary.embed_errors == 0
            )
            if store is not None:
                now = datetime.now(UTC)
                await store.save(
                    cfg.tenant,
                    SourceState(
                        source_name=source.name,
                        connector=name,
                        cursor=change_set.cursor if advance else _old(state, "cursor"),
                        settings_fingerprint=(
                            fingerprint if advance else _old(state, "settings_fingerprint")
                        ),
                        last_run_at=now,
                        last_status="succeeded",
                        last_error=None,
                        last_success_at=now,
                        last_embed_errors=summary.embed_errors,
                        consecutive_failures=0,
                    ),
                )
            for reason, count in collected.skipped.items():
                record_ingestion_skip(connector=name, reason=reason, count=count)
            record_ingestion_run(
                connector=name,
                status="succeeded",
                documents=summary.parents,
                chunks=summary.chunks,
                duration_seconds=time.perf_counter() - started,
                tombstoned=tombstoned,
            )
            span.set_attribute("skipped", summary.skipped)
            span.set_attribute("unchanged", summary.unchanged)
            if tombstoned is not None:
                span.set_attribute("tombstoned", tombstoned)
            return summary
        except Exception as exc:
            failure = redact(str(exc) or type(exc).__name__, replacements)
            log.error("ingest of %s failed: %s", label, failure)
            span.set_status(Status(StatusCode.ERROR, failure))
            record_ingestion_run(
                connector=name, status="failed", duration_seconds=time.perf_counter() - started
            )
            if store is not None:
                await _save_failure(store, cfg, source, name, state, failure, replacements)
            if not redact_errors:
                raise
        except BaseException:
            record_ingestion_run(
                connector=name, status="failed", duration_seconds=time.perf_counter() - started
            )
            raise
        finally:
            if catalog is not None:
                await catalog.close()
    # Raised outside the `except` block so the original is neither cause nor context.
    raise SourceRunError(failure)


def _old(state: SourceState | None, field: str) -> Any:
    return getattr(state, field) if state is not None else None


async def _save_failure(
    store: SourceStateStore,
    cfg: openCGConfig,
    source: IngestionSourceCfg,
    connector: str,
    state: SourceState | None,
    failure: str,
    replacements: dict[str, str],
) -> None:
    try:
        await store.save(
            cfg.tenant,
            SourceState(
                source_name=source.name,
                connector=connector,
                cursor=_old(state, "cursor"),
                settings_fingerprint=_old(state, "settings_fingerprint"),
                last_run_at=datetime.now(UTC),
                last_status="failed",
                last_error=failure,
                last_success_at=_old(state, "last_success_at"),
                last_embed_errors=state.last_embed_errors if state is not None else 0,
                consecutive_failures=(state.consecutive_failures if state is not None else 0) + 1,
            ),
        )
    except Exception as exc:
        log.warning(
            "could not save the state of source %r: %s", source.name, redact(str(exc), replacements)
        )
