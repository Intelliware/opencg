"""Ingestion runner: takes a stream of GitDocuments, dispatches each file
between the symbol chunker (code) and the paragraph chunker (text), embeds
chunks via Ollama, upserts catalog rows + Qdrant points, and writes the
code graph for code files. After a complete run it tombstones what the
repository no longer holds (the removal sweep)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import tempfile
import time
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from string import Formatter

import httpx
from opencg_pipeline.graph.extract import extract_for_chunk
from opencg_pipeline.providers import ChatProvider, ProviderResponseError
from opencg_pipeline.registry import build_chat, build_embeddings
from opencg_pipeline.security import insert_access_row
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_pipeline.storage.vector import VectorIndex
from opencg_shared import openCGConfig, record_stage_tokens, setup_otel, stage_span
from opencg_shared.logs import correlation_scope
from opencg_shared.metrics import record_ingestion_run
from opencg_shared.otel import current_correlation_id
from opentelemetry import trace

from opencg_ingestion.chunking import chunk_code_by_symbols, chunk_text, is_code_path
from opencg_ingestion.connectors.git import GitDocument
from opencg_ingestion.describe import DOCUMENT_ONLY_KEYS, chunk_fields, description_metadata
from opencg_ingestion.graph_writer import write_code_graph
from opencg_ingestion.graphifyy_adapter import extract_code_graph, extractor_version
from opencg_ingestion.markdown import MARKDOWN_EXTS
from opencg_ingestion.reextract import current_extractor_version
from opencg_ingestion.text_graph_writer import load_vocabulary, write_text_graph
from opencg_ingestion.understand import is_current, understand_document

log = logging.getLogger(__name__)


_SOURCE = "git"


@dataclass(frozen=True)
class RunActor:
    """Who a run's sweep tombstones are attributed to in `access_audit_log`."""

    principal: str
    roles: tuple[str, ...] = ()
    auth_method: str = "cli"


# The CLI runs through `docker compose exec`, with no authenticated identity.
CLI_ACTOR = RunActor(principal="opencg-ingest")


@dataclass(frozen=True)
class Sweep:
    """What the removal sweep needs: the repository, the run's start on the
    database clock (read before the clone), the actor, and the entity IDs of
    files the walk found but could not read (kept, with their chunks)."""

    repo_prefix: str
    started_at: datetime
    actor: RunActor = CLI_ACTOR
    unreadable: frozenset[str] = frozenset()


@dataclass(frozen=True)
class IngestionSummary:
    parents: int
    chunks: int
    document_limit: int | None = None
    chunk_limit: int | None = None
    documents_truncated: bool = False
    chunks_truncated: bool = False
    # add-document-understanding: understandings written, skipped as current, failed.
    understandings_generated: int = 0
    understandings_skipped: int = 0
    understandings_failed: int = 0

    # Entities the removal sweep tombstoned; None when it did not run.
    tombstoned: int | None = None

    def __iter__(self):
        yield self.parents
        yield self.chunks


def embedding_input(cfg: openCGConfig, *, title: str, heading_path: str, text: str) -> str:
    """The text embedded for one chunk (improve-retrieval-basics, design D3).

    With `retrieval.basics.document_profile` on: the profile's document prefix and
    template, filled with the title, heading path and chunk text. A line whose
    fields all come out empty is left out, and so is a blank line before any
    text; literal lines are kept. Off: the raw chunk text, as before. The stored
    text is always the raw chunk. The config loader has already checked the
    template's fields.
    """
    if not cfg.retrieval.basics.document_profile:
        return text
    profile = cfg.embeddings.profile
    values = {"title": title or "", "heading_path": heading_path or "", "text": text}
    lines: list[str] = []
    for line in profile.document_template.split("\n"):
        has_fields = any(name is not None for _, name, _, _ in Formatter().parse(line))
        filled = line.format_map(values)
        if not filled.strip() and (has_fields or not lines):
            continue
        lines.append(filled)
    return profile.document_prefix + "\n".join(lines)


async def ingest_documents(
    docs: Iterable[GitDocument],
    *,
    cfg: openCGConfig,
    max_documents: int | None = None,
    max_chunks: int | None = None,
    run_id: str | None = None,
    classification: str = "internal",
    sweep: Sweep | None = None,
) -> IngestionSummary:
    """Ingest documents, optionally stopping at deterministic smoke/canary bounds.

    Every span of the run carries `correlation_id = run_id` (generated when
    the caller doesn't pass one). With `sweep`, a run that wrote every document
    without hitting a limit then tombstones what it did not write.
    """
    run_id = run_id or f"ingest-{uuid.uuid4()}"
    tracer = setup_otel(
        "opencg-ingestion",
        cfg.telemetry.service_namespace,
        config_endpoint=cfg.telemetry.otlp_endpoint,
        export_logs=cfg.telemetry.export_logs,
    )
    catalog = CatalogStore(cfg.postgres.url)
    vector = VectorIndex(
        url=cfg.qdrant.url,
        collection_prefix=cfg.qdrant.collection_prefix,
        vector_size=cfg.qdrant.vector_size,
        distance=cfg.qdrant.distance,
    )
    embeddings = build_embeddings(cfg)
    # Chat client for LLM-based text extraction (per text chunk; code files use
    # graphifyy) and the document understanding (per parent document). Both are
    # switched on their own and skipped when no chat endpoint is configured.
    understanding_cfg = cfg.ingestion.understanding
    extract_on = cfg.providers.extraction.enabled
    understand_on = understanding_cfg.enabled
    chat: ChatProvider | None = None
    vocabulary: list[str] = []
    chat_endpoint = cfg.endpoint_for("chat")
    if (extract_on or understand_on) and chat_endpoint is not None and chat_endpoint.base_url:
        chat = build_chat(chat_endpoint)
    understand_on = understand_on and chat is not None
    await catalog.connect()
    if chat is not None and extract_on:
        try:
            vocabulary = await load_vocabulary(catalog, cfg.tenant)
        except Exception as exc:
            # Without vocabulary the extractor would emit garbage; the
            # understanding doesn't need it.
            log.warning("could not load relationship vocabulary: %s", exc)
    understood = {"generated": 0, "skipped": 0, "failed": 0}
    parents = 0
    chunks_total = 0
    documents_truncated = False
    chunks_truncated = False
    tombstoned: int | None = None
    seen: set[str] = set()
    # One root span per run; entered by hand so the long loop below keeps its
    # indentation. Closed in the `finally`.
    run_cm = tracer.start_as_current_span("ingestion.run")
    run_span = run_cm.__enter__()
    run_span.set_attribute("correlation_id", run_id)
    run_span.set_attribute("connector", "git")
    try:
        await vector.ensure_collection("git")
        for doc_index, doc in enumerate(docs):
            if max_documents is not None and doc_index >= max_documents:
                documents_truncated = True
                break
            if max_chunks is not None and chunks_total >= max_chunks:
                chunks_truncated = True
                break
            parents += 1
            seen.add(doc.entity_id)
            # Write parent entity (the whole file row).
            await catalog.insert_entity(
                tenant=cfg.tenant,
                entity_id=doc.entity_id,
                source=doc.source,
                source_uri=doc.source_uri,
                source_revision=doc.source_revision,
                title=doc.title,
                body=doc.body,
                content_hash=doc.content_hash,
                classification=classification,
                owner=doc.owner,
                description=doc.description,
                metadata=doc.metadata,
            )

            path = Path(doc.metadata.get("path", doc.title))
            code = is_code_path(path)
            # Chunks describe themselves and carry no front matter (design D6, D7).
            chunk_base = {k: v for k, v in doc.metadata.items() if k not in DOCUMENT_ONLY_KEYS}

            if code:
                # Symbol-chunk + write the code graph. Failures fall back to
                # paragraph chunking and skip the graph for that file — the
                # ingest does not abort.
                chunks, code_graph = await _extract_code(tracer, doc, path)
            else:
                chunks = chunk_text(doc.body, headings=path.suffix.lower() in MARKDOWN_EXTS)
                code_graph = None

            for ch_index, ch in enumerate(chunks):
                if max_chunks is not None and chunks_total >= max_chunks:
                    chunks_truncated = True
                    break
                chunk_id = _chunk_id(doc, ch, ch_index, is_code=code)
                seen.add(chunk_id)
                fragment_uri_for_log = f"{doc.source_uri}#chunk={ch_index}"
                ch_description, ch_source = chunk_fields(
                    ch.text, str(path), source_uri=fragment_uri_for_log
                )
                meta = {
                    **chunk_base,
                    **ch.metadata,
                    "chunk_index": ch_index,
                    **description_metadata(ch_description, ch_source),
                }
                fragment_uri = (
                    f"{doc.source_uri}#symbol={ch.metadata['symbol_id']}"
                    if ch.metadata.get("symbol_id")
                    else f"{doc.source_uri}#chunk={ch_index}"
                )
                title_suffix = (
                    f" :: {ch.metadata['symbol_id']}"
                    if ch.metadata.get("symbol_id")
                    else f" (chunk {ch_index})"
                )
                await catalog.insert_entity(
                    tenant=cfg.tenant,
                    entity_id=chunk_id,
                    source=doc.source,
                    source_uri=fragment_uri,
                    source_revision=doc.source_revision,
                    parent_entity_id=doc.entity_id,
                    title=f"{doc.title}{title_suffix}",
                    body=ch.text,
                    content_hash=doc.content_hash,
                    classification=classification,
                    owner=doc.owner,
                    description=ch_description,
                    metadata=meta,
                )
                try:
                    emb = await embeddings.embed(
                        embedding_input(
                            cfg,
                            title=doc.title,
                            heading_path=ch.metadata.get("heading_path", ""),
                            text=ch.text,
                        )
                    )
                except (httpx.HTTPError, ProviderResponseError) as exc:
                    log.error(
                        "embed failed for %s chunk %d: %s",
                        doc.source_uri,
                        ch_index,
                        type(exc).__name__,
                    )
                    continue
                record_stage_tokens(
                    stage="ingest_embed",
                    tenant=cfg.tenant,
                    tokens_in=emb.tokens_in,
                    tokens_out=0,
                    model=emb.model,
                    provider=emb.provider,
                )
                payload = {
                    "tenant": cfg.tenant,
                    "entity_id": chunk_id,
                    "parent_entity_id": doc.entity_id,
                    "source": "git",
                    "source_uri": doc.source_uri,
                    "title": doc.title,
                    "text": ch.text,
                    "classification": classification,
                    "chunk_index": ch_index,
                }
                if cfg.retrieval.basics.document_profile:
                    payload["embed_profile"] = cfg.embeddings.profile.name
                    payload["embed_profile_fingerprint"] = (
                        cfg.embeddings.profile.document_fingerprint
                    )
                if ch.metadata.get("symbol_id"):
                    payload["symbol_id"] = ch.metadata["symbol_id"]
                await vector.upsert(
                    source="git",
                    entity_id=chunk_id,
                    vector=emb.vector,
                    payload=payload,
                )
                chunks_total += 1

                # LLM-based text extraction. Code chunks are skipped because
                # the deterministic graphifyy result for the whole file is
                # written below. For text chunks (markdown, yaml, etc.), each
                # chunk individually gets the LLM extractor. Best-effort —
                # a failed chunk doesn't abort the loop.
                if not code and chat is not None and extract_on and vocabulary:
                    try:
                        result, _telemetry = await extract_for_chunk(
                            chunk_text=ch.text,
                            chunk_entity_id=chunk_id,
                            vocabulary=vocabulary,
                            chat=chat,
                            tenant=cfg.tenant,
                            min_confidence=cfg.providers.extraction.min_confidence,
                            timeout_seconds=cfg.providers.extraction.timeout_seconds,
                        )
                        if result.concepts or result.relations:
                            await write_text_graph(
                                catalog=catalog,
                                tenant=cfg.tenant,
                                chunk_entity_id=chunk_id,
                                result=result,
                                extractor_version=current_extractor_version(chat.model),
                            )
                    except Exception as exc:
                        log.info(
                            "text extractor skipped for %s chunk %d: %s",
                            doc.source_uri,
                            ch_index,
                            type(exc).__name__,
                        )

            # Persist the graph for code files. Best-effort — a graph write
            # failure must NOT roll back the chunk inserts above.
            if code and code_graph is not None:
                try:
                    await write_code_graph(
                        catalog=catalog,
                        tenant=cfg.tenant,
                        file_entity_id=doc.entity_id,
                        graphify_result=code_graph,
                    )
                except Exception as exc:
                    log.warning(
                        "graph_writer failed for %s: %s", doc.source_uri, type(exc).__name__
                    )

            # The document's understanding, once its chunks are written (D4).
            # Best-effort: never fails the ingest.
            if understand_on and chat is not None:
                outcome = await _understand(catalog, chat, cfg, doc)
                understood[outcome] += 1

        if sweep is not None:
            if documents_truncated or chunks_truncated:
                run_span.set_attribute("tombstone_skipped", True)
            else:
                tombstoned = await _sweep_removed(
                    catalog, tenant=cfg.tenant, sweep=sweep, seen=seen, run_id=run_id
                )
                run_span.set_attribute("tombstoned", tombstoned)
                await _drop_tombstoned_points(catalog, vector, tenant=cfg.tenant, sweep=sweep)
    finally:
        run_span.set_attribute("documents", parents)
        run_span.set_attribute("chunks", chunks_total)
        for key, count in understood.items():
            run_span.set_attribute(f"understandings_{key}", count)
        run_cm.__exit__(None, None, None)
        await catalog.close()
        await vector.close()
        await embeddings.close()
        if chat is not None:
            await chat.close()
    return IngestionSummary(
        parents=parents,
        chunks=chunks_total,
        document_limit=max_documents,
        chunk_limit=max_chunks,
        documents_truncated=documents_truncated,
        chunks_truncated=chunks_truncated,
        understandings_generated=understood["generated"],
        understandings_skipped=understood["skipped"],
        understandings_failed=understood["failed"],
        tombstoned=tombstoned,
    )


async def _understand(catalog: CatalogStore, chat: ChatProvider, cfg: openCGConfig, doc) -> str:
    """Generate and store one document's understanding: `generated`, `skipped` or `failed`.

    Skipped when the stored one was written for the same content, model and
    prompt (D4). Every error is caught: the ingest goes on.
    """
    try:
        stored = await catalog.understanding_state(tenant=cfg.tenant, entity_id=doc.entity_id)
        if is_current(stored, content_hash=doc.content_hash, model=chat.model):
            return "skipped"
        fields = dict(doc.metadata.get("front_matter") or {})
        if doc.owner:
            fields["owner"] = doc.owner
        outcome = await understand_document(
            chat=chat,
            understanding_cfg=cfg.ingestion.understanding,
            tenant=cfg.tenant,
            entity_id=doc.entity_id,
            source_uri=doc.source_uri,
            title=doc.title,
            body=doc.body,
            content_hash=doc.content_hash,
            fields=fields,
        )
        result = outcome.understanding
        if result is None:
            await catalog.record_understanding_failure(
                tenant=cfg.tenant, entity_id=doc.entity_id, reason=outcome.reason or "provider"
            )
            return "failed"
        await catalog.store_understanding(
            tenant=cfg.tenant, entity_id=doc.entity_id, text=result.text, meta=result.meta
        )
        return "generated"
    except Exception as exc:
        log.warning("understanding not stored for %s: %s", doc.source_uri, exc)
        return "failed"


def _sweep_audit_row(*, sweep: Sweep, tenant: str, entity_id: str, run_id: str) -> dict:
    """The `access_audit_log` row for one sweep tombstone (design D4).

    The authority is the run's own `ingestion.run` decision, so no OPA decision
    is claimed: the policy columns stay null.
    """
    return {
        "correlation_id": run_id,
        "service": "ingestion",
        "principal": sweep.actor.principal,
        "roles": list(sweep.actor.roles),
        "tenant": tenant,
        "auth_method": sweep.actor.auth_method,
        "action": "entity.tombstone",
        "resource": entity_id,
        "decision": "allow",
        "reason": "source_removed",
        "policy_package": None,
        "policy_revision": None,
    }


async def _sweep_removed(
    catalog: CatalogStore, *, tenant: str, sweep: Sweep, seen: set[str], run_id: str
) -> int:
    """Tombstone every live entity under the repository prefix the run did not write.

    Each goes through the audited per-entity tombstone, guarded by the run's
    start so a row another run wrote since is left alone. Candidates arrive
    chunks first. A failure (including the audit insert) propagates and fails
    the run; tombstones already committed stay, and the next run finds the rest.
    """
    candidates = await catalog.stale_entities(
        tenant=tenant,
        source=_SOURCE,
        uri_prefix=sweep.repo_prefix,
        written_before=sweep.started_at,
    )
    count = 0
    for entity_id, parent_id in candidates:
        if entity_id in seen or entity_id in sweep.unreadable or parent_id in sweep.unreadable:
            continue
        row = _sweep_audit_row(sweep=sweep, tenant=tenant, entity_id=entity_id, run_id=run_id)

        async def write_audit(conn, row=row) -> None:
            await insert_access_row(conn, row)

        updated = await catalog.tombstone(
            tenant=tenant,
            entity_id=entity_id,
            on_conn=write_audit,
            written_before=sweep.started_at,
        )
        if updated is not None:
            count += 1
    if count:
        log.info("tombstoned %d entities no longer in %s", count, sweep.repo_prefix)
    return count


async def _drop_tombstoned_points(
    catalog: CatalogStore, vector: VectorIndex, *, tenant: str, sweep: Sweep
) -> None:
    """Best-effort: delete the vector points of every tombstoned chunk under the prefix.

    Reading the current state retries points an earlier failed cleanup left and
    spares a chunk a concurrent run restored. Retrieval drops tombstoned hits
    anyway, so a failure only costs overfetch slots.
    """
    try:
        ids = await catalog.tombstoned_chunk_ids(
            tenant=tenant, source=_SOURCE, uri_prefix=sweep.repo_prefix
        )
        await vector.delete(source=_SOURCE, entity_ids=ids)
    except Exception as exc:
        log.warning("vector cleanup failed for %s: %s", sweep.repo_prefix, exc)


async def _database_now(cfg: openCGConfig) -> datetime:
    catalog = CatalogStore(cfg.postgres.url)
    await catalog.connect()
    try:
        return await catalog.now()
    finally:
        await catalog.close()


def _safe_relpath(doc: GitDocument, path: Path) -> Path:
    """The repo-relative path under which to materialise a code file.

    graphifyy derives node labels and symbol ids from the file path, so we
    must preserve the real name. The git connector only carries a relative
    path (`doc.metadata["path"]`), which may contain a leading `/` or `..`
    segments; strip those so the join can never escape the temp directory.
    """
    raw = doc.metadata.get("path") or doc.title or path.name or "file"
    parts = [p for p in Path(raw).parts if p not in ("", ".", "..", "/", "\\")]
    return Path(*parts) if parts else Path(path.name or "file")


@contextlib.contextmanager
def _materialised_code_path(doc: GitDocument, path: Path) -> Iterator[Path]:
    """Yield an on-disk path graphifyy can read, named after the real source.

    The git connector hands us only a body and a repo-relative path — never an
    on-disk location — so for code files we write the body under its true
    relative path inside a throwaway temp directory. If `path` is already a
    genuine absolute file on disk (a future connector might provide one), we
    pass it straight through without copying. The temp tree is always removed,
    including when the caller raises.
    """
    if path.is_absolute() and path.exists():
        yield path
        return

    tmpdir = tempfile.mkdtemp(prefix="opencg-code-")
    try:
        dest = Path(tmpdir) / _safe_relpath(doc, path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(doc.body, encoding="utf-8")
        yield dest
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def _extract_code(
    tracer: trace.Tracer, doc: GitDocument, path: Path
) -> tuple[list, dict | None]:
    """Extract the file once; chunk it AND keep the raw graphify result.

    Wrapped in an OTel span (`pipeline.graph_extract_code`) with zero token
    counts so observability tooling sees the deterministic extractor.
    Failures fall back to text chunking for embedding and skip the graph.
    """
    start = time.perf_counter()
    with stage_span(tracer, "pipeline.graph_extract_code", current_correlation_id()) as span:
        span.set_attribute("model", "graphifyy")
        span.set_attribute("provider", "graphifyy")
        span.set_attribute("extractor_version", extractor_version())
        span.set_attribute("tokens_in", 0)
        span.set_attribute("tokens_out", 0)
        try:
            # graphifyy names nodes/symbols after the file path, so materialise
            # the body under its real repo-relative name (the temp tree is torn
            # down when the context exits — including on the failure path below).
            with _materialised_code_path(doc, path) as use_path:
                repo_root = (
                    None
                    if use_path == path
                    else use_path.parents[len(_safe_relpath(doc, path).parts) - 1]
                )
                graphify_result = extract_code_graph(use_path, repo_root=repo_root)
                chunks = chunk_code_by_symbols(use_path, doc.body, graph=graphify_result)
                span.set_attribute("symbols", len(graphify_result.get("nodes", [])))
                span.set_attribute("chunks", len(chunks))
        except Exception as exc:
            log.warning(
                "graphifyy failed for %s: %s; using text chunker",
                doc.source_uri,
                type(exc).__name__,
            )
            # The type only: the exception message can quote the document, and
            # span events reach the collector's log and Tempo.
            span.set_attribute("error.type", type(exc).__name__)
            return chunk_text(doc.body, headings=False), None
        span.set_attribute("latency_ms", int((time.perf_counter() - start) * 1000))
        return chunks, graphify_result


_CHUNK_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000002")
_SYMBOL_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000003")


def _chunk_id(doc: GitDocument, ch, ch_index: int, *, is_code: bool) -> str:
    """Stable chunk id derivation.

    Text chunks: `uuid5(_CHUNK_NS, "{parent_id}:{index}")`.
    Symbol chunks: `uuid5(_SYMBOL_NS, "{parent_id}:{symbol_id}[:{index}]")` —
        the trailing index is used only when a single symbol was paragraph-
        split (so each sub-chunk gets a unique id).
    """
    symbol_id = ch.metadata.get("symbol_id") if ch.metadata else None
    if is_code and symbol_id:
        # Big symbols get split — disambiguate via index when `split=True`.
        key = (
            f"{doc.entity_id}:{symbol_id}:{ch_index}"
            if ch.metadata.get("split")
            else f"{doc.entity_id}:{symbol_id}"
        )
        return str(uuid.uuid5(_SYMBOL_NS, key))
    return str(uuid.uuid5(_CHUNK_NS, f"{doc.entity_id}:{ch_index}"))


async def run(
    repo_url: str,
    cfg: openCGConfig,
    *,
    max_documents: int | None = None,
    max_chunks: int | None = None,
    run_id: str | None = None,
    classification: str = "internal",
    actor: RunActor = CLI_ACTOR,
) -> IngestionSummary:
    """Clone, walk and ingest one repository; counts the run per connector.

    Every line the run logs, from the clone to the final "ingestion run
    finished" line, carries `correlation_id = run_id`.
    """
    from opencg_ingestion.connectors.git import ingest_repo, repo_prefix

    run_id = run_id or f"ingest-{uuid.uuid4()}"
    started = time.perf_counter()
    with correlation_scope(run_id):
        try:
            # Before the clone: a row a concurrent run writes during the clone or
            # walk must count as newer than this run.
            started_at = await _database_now(cfg)
            unreadable: set[str] = set()
            docs = list(
                ingest_repo(
                    repo_url,
                    cfg.tenant,
                    content_titles=cfg.retrieval.basics.document_profile,
                    unreadable=unreadable,
                )
            )
            log.info("ingesting %d documents from %s", len(docs), repo_url)
            summary = await ingest_documents(
                docs,
                cfg=cfg,
                max_documents=max_documents,
                max_chunks=max_chunks,
                run_id=run_id,
                classification=classification,
                sweep=Sweep(
                    repo_prefix=repo_prefix(repo_url),
                    started_at=started_at,
                    actor=actor,
                    unreadable=frozenset(unreadable),
                ),
            )
        except BaseException as exc:
            duration = time.perf_counter() - started
            record_ingestion_run(connector="git", status="failed", duration_seconds=duration)
            log.error(
                "ingestion run finished",
                extra={
                    "fields": {
                        "status": "failed",
                        "error_type": type(exc).__name__,
                        "duration_ms": int(duration * 1000),
                    }
                },
            )
            raise
        duration = time.perf_counter() - started
        record_ingestion_run(
            connector="git",
            status="succeeded",
            documents=summary.parents,
            chunks=summary.chunks,
            tombstoned=summary.tombstoned or 0,
            duration_seconds=duration,
        )
        log.info(
            "ingestion run finished",
            extra={
                "fields": {
                    "status": "succeeded",
                    "documents": summary.parents,
                    "chunks": summary.chunks,
                    "duration_ms": int(duration * 1000),
                }
            },
        )
    return summary


def run_sync(
    repo_url: str,
    cfg: openCGConfig,
    *,
    max_documents: int | None = None,
    max_chunks: int | None = None,
    classification: str = "internal",
) -> IngestionSummary:
    return asyncio.run(
        run(
            repo_url,
            cfg,
            max_documents=max_documents,
            max_chunks=max_chunks,
            classification=classification,
        )
    )
