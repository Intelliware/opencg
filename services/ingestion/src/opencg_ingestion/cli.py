"""opencg-ingest CLI."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime

import click
from opencg_shared import load_config, openCGConfig, setup_otel
from opencg_shared.authz import is_valid_classification
from opencg_shared.logs import configure_logging, correlation_scope

from opencg_ingestion.backfill import MissingDescriptionColumn, backfill_descriptions
from opencg_ingestion.backfill_understanding import (
    MissingUnderstandingColumn,
    backfill_understanding,
)
from opencg_ingestion.pipeline_runner import IngestionSummary, run_sync
from opencg_ingestion.reextract import reextract_sync
from opencg_ingestion.sources import SourceError, resolve_sources

log = logging.getLogger(__name__)


@click.group()
def main() -> None:
    """openCG ingestion CLI."""
    # JSON lines on stderr; stdout carries only the command's summary.
    configure_logging("opencg-ingestion")


_tenant_option = click.option(
    "--tenant",
    default=None,
    help="Tenant to write for; must be listed in tenancy.tenants. Defaults to the deployment tenant.",
)


def _listed_tenant(cfg: openCGConfig, tenant: str | None) -> str:
    tenant = tenant or cfg.tenant
    if tenant not in cfg.tenancy.tenants:
        listed = ", ".join(cfg.tenancy.tenants)
        raise click.BadParameter(
            f"{tenant!r} is not listed (tenants: {listed})", param_hint="--tenant"
        )
    return tenant


def _telemetry(cfg: openCGConfig) -> None:
    """Tracing and log export before the clone, so a run's first lines are exported."""
    setup_otel(
        "opencg-ingestion",
        cfg.telemetry.service_namespace,
        config_endpoint=cfg.telemetry.otlp_endpoint,
        export_logs=cfg.telemetry.export_logs,
    )


@main.command("detect-communities")
@click.option(
    "--force", is_flag=True, help="Run even when the graph is unchanged since the last run."
)
def detect_communities(force: bool) -> None:
    """Run community detection once and print the run record (add-graph-communities)."""
    from opencg_ingestion.communities.job import run_on_url

    cfg = load_config()
    if not cfg.graph.communities.enabled:
        raise click.ClickException(
            "graph.communities.enabled is false; set OPENCG__GRAPH__COMMUNITIES__ENABLED=true"
        )
    _telemetry(cfg)
    result = asyncio.run(run_on_url(cfg.postgres.url, cfg, trigger="cli", force=force))
    if result.outcome == "locked":
        click.echo("locked: a community detection run is already in progress")
        return
    click.echo(
        f"{result.outcome} run={result.run_id} communities={result.community_count}"
        + (f" error={result.error}" if result.error else "")
    )
    if result.outcome == "failed":
        raise click.ClickException("community detection failed")


@main.command()
@click.argument("repo_url")
@click.option(
    "--max-documents",
    type=click.IntRange(min=1),
    default=None,
    help="Stop after this many repository documents.",
)
@click.option(
    "--max-chunks",
    type=click.IntRange(min=1),
    default=None,
    help="Stop after this many chunks across all documents.",
)
@click.option(
    "--classification",
    default="internal",
    show_default=True,
    help="Classification for every entity the run creates: public, internal or "
    "confidential:<domain>.",
)
@_tenant_option
def git(
    repo_url: str,
    max_documents: int | None,
    max_chunks: int | None,
    classification: str,
    tenant: str | None,
) -> None:
    """Ingest a public git repository (clone, walk, embed)."""
    if not is_valid_classification(classification):
        raise click.BadParameter(
            "must be public, internal or confidential:<domain> "
            "(domain: lowercase letters, digits and hyphens)",
            param_hint="--classification",
        )
    cfg = load_config()
    tenant = _listed_tenant(cfg, tenant)
    _telemetry(cfg)
    summary = run_sync(
        repo_url,
        cfg,
        tenant,
        max_documents=max_documents,
        max_chunks=max_chunks,
        classification=classification,
    )
    limits = []
    if summary.document_limit is not None:
        limits.append(f"max_documents={summary.document_limit}")
    if summary.chunk_limit is not None:
        limits.append(f"max_chunks={summary.chunk_limit}")
    truncation = []
    if summary.documents_truncated:
        truncation.append("documents")
    if summary.chunks_truncated:
        truncation.append("chunks")
    suffix = f" limits={','.join(limits)}" if limits else ""
    suffix += f" truncated={','.join(truncation)}" if truncation else " truncated=none"
    suffix += (
        " tombstoned=skipped" if summary.tombstoned is None else f" tombstoned={summary.tombstoned}"
    )
    click.echo(
        f"Ingested {summary.parents} files / {summary.chunks} chunks from {repo_url}{suffix}"
    )
    click.echo(
        f"Understandings: generated={summary.understandings_generated} "
        f"skipped={summary.understandings_skipped} failed={summary.understandings_failed}"
    )


@main.command("worker")
def worker_cmd() -> None:
    """Run the enrichment worker (add-background-enrichment): health on port 8190."""
    from opencg_ingestion.enrichment.worker import serve

    cfg = load_config()
    _telemetry(cfg)
    asyncio.run(serve(cfg))


@main.group("enrichment")
def enrichment_group() -> None:
    """Enrichment jobs."""


@enrichment_group.command("run")
@click.argument("schedule")
def enrichment_run(schedule: str) -> None:
    """Run one enrichment schedule once, ignoring its interval."""
    from opencg_ingestion.enrichment.worker import run_schedule_once

    cfg = load_config()
    _telemetry(cfg)
    try:
        ran = asyncio.run(run_schedule_once(cfg, schedule))
    except StopIteration:
        raise click.ClickException(f"no schedule named {schedule!r} is registered") from None
    click.echo(f"{schedule}: {'ran' if ran else 'skipped (another worker holds the lock)'}")


@main.command("source")
@click.argument("name")
@click.option("--full", is_flag=True, help="Ignore the saved cursor and list the whole source.")
def source(name: str, full: bool) -> None:
    """Run one configured source once, with its saved cursor, and save its state."""
    from opencg_ingestion.sync import CLI_ACTOR, run_source

    cfg = load_config()
    try:
        resolved = resolve_sources(cfg)
    except SourceError as exc:
        raise click.ClickException(str(exc)) from None
    if name not in resolved:
        known = ", ".join(sorted(resolved)) or "none"
        raise click.ClickException(f"unknown source {name!r} (configured: {known})")
    setup_otel(
        "opencg-ingestion",
        cfg.telemetry.service_namespace,
        config_endpoint=cfg.telemetry.otlp_endpoint,
    )
    summary = asyncio.run(
        run_source(resolved[name].source, cfg, cfg.tenant, actor=CLI_ACTOR, use_cursor=not full)
    )
    click.echo(_source_summary(name, summary))


def _source_summary(name: str, summary: IngestionSummary) -> str:
    if summary.unchanged:
        return f"Source {name}: unchanged source={name}"
    tombstoned = summary.tombstoned or 0
    return (
        f"Ingested {summary.parents} files / {summary.chunks} chunks from source {name} "
        f"source={name} tombstoned={tombstoned} skipped={summary.skipped} "
        f"embed_errors={summary.embed_errors}"
    )


@main.command("re-extract")
@click.option("--source", default=None, help="Only re-extract chunks from this source.")
@click.option(
    "--since",
    type=click.DateTime(formats=["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"]),
    default=None,
    help="Only re-extract chunks updated on or after this timestamp.",
)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Re-extract every selected chunk, even ones with a current extraction record.",
)
@_tenant_option
def re_extract(source: str | None, since: datetime | None, force: bool, tenant: str | None) -> None:
    """Re-run graph extraction over existing text chunks."""
    cfg = load_config()
    tenant = _listed_tenant(cfg, tenant)
    _telemetry(cfg)
    started = time.perf_counter()
    with correlation_scope(f"reextract-{uuid.uuid4()}"):
        summary = reextract_sync(cfg, tenant, source=source, since=since, force=force)
        log.info(
            "re-extract finished",
            extra={
                "fields": {
                    "succeeded": summary.succeeded,
                    "failed": summary.failed,
                    "skipped": summary.skipped,
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                }
            },
        )
    click.echo(
        "Re-extract complete: "
        f"succeeded={summary.succeeded} failed={summary.failed} skipped={summary.skipped}"
    )


@main.command("induce-kinds")
@click.option(
    "--source",
    required=True,
    help="The source to induce kinds from: a repository name or git://<repo>/.",
)
def induce_kinds(source: str) -> None:
    """Propose concept kinds from a source's concepts (one pass per classification)."""
    from opencg_ingestion.ontology import ChatNotConfigured, describe, induce_sync

    try:
        summary = induce_sync(load_config(), source)
    except ChatNotConfigured as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Kind induction complete: {describe(summary)}")


@main.command("classify-concepts")
@click.option("--source", default=None, help="Only concepts from this source.")
@click.option("--limit", type=click.IntRange(min=1), default=None, help="At most N concepts.")
def classify_concepts(source: str | None, limit: int | None) -> None:
    """Assign kinds to unkinded concepts with the chat model."""
    from opencg_ingestion.ontology import ChatNotConfigured, classify_sync, describe

    try:
        summary = classify_sync(load_config(), source, limit)
    except ChatNotConfigured as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Classification complete: {describe(summary)}")


@main.command("backfill-descriptions")
@click.option("--dry-run", is_flag=True, help="Print the counts and write nothing.")
@click.option(
    "--batch-size",
    type=click.IntRange(min=1),
    default=500,
    show_default=True,
    help="Rows read per keyset batch.",
)
def backfill_descriptions_cmd(dry_run: bool, batch_size: int) -> None:
    """Recompute entity descriptions, front matter and owner from stored bodies."""
    cfg = load_config()
    try:
        summary = asyncio.run(_backfill(cfg, dry_run=dry_run, batch_size=batch_size))
    except MissingDescriptionColumn as exc:
        raise click.ClickException(str(exc)) from None
    click.echo(summary.report(dry_run=dry_run))


async def _backfill(cfg, *, dry_run: bool, batch_size: int):
    from opencg_pipeline.storage.catalog import CatalogStore

    catalog = CatalogStore(cfg.postgres.url)
    await catalog.connect()
    try:
        return await backfill_descriptions(
            catalog._require_pool(), tenant=cfg.tenant, dry_run=dry_run, batch_size=batch_size
        )
    finally:
        await catalog.close()


@main.command("backfill-understanding")
@click.option(
    "--limit",
    type=click.IntRange(min=1),
    default=None,
    help="Stop after calling the model for this many documents.",
)
@click.option("--force", is_flag=True, help="Regenerate even current understandings.")
@click.option(
    "--dry-run",
    is_flag=True,
    help="Count the documents to call and estimate input tokens; make no model call.",
)
@click.option(
    "--batch-size",
    type=click.IntRange(min=1),
    default=50,
    show_default=True,
    help="Documents read per keyset batch.",
)
def backfill_understanding_cmd(
    limit: int | None, force: bool, dry_run: bool, batch_size: int
) -> None:
    """Generate document understandings from stored bodies; rerunning resumes."""
    cfg = load_config()
    try:
        summary = asyncio.run(
            _backfill_understanding(
                cfg, limit=limit, force=force, dry_run=dry_run, batch_size=batch_size
            )
        )
    except MissingUnderstandingColumn as exc:
        raise click.ClickException(str(exc)) from None
    click.echo("Done. " + summary.report(dry_run=dry_run))


async def _backfill_understanding(
    cfg, *, limit: int | None, force: bool, dry_run: bool, batch_size: int
):
    from opencg_pipeline.registry import build_chat
    from opencg_pipeline.storage.catalog import CatalogStore

    endpoint = cfg.endpoint_for("chat")
    if endpoint is None or not endpoint.base_url:
        raise click.ClickException("no chat endpoint configured (providers.chat)")
    chat = None if dry_run else build_chat(endpoint)
    catalog = CatalogStore(cfg.postgres.url)
    await catalog.connect()
    try:
        return await backfill_understanding(
            catalog._require_pool(),
            chat=chat,
            understanding_cfg=cfg.ingestion.understanding,
            tenant=cfg.tenant,
            model=endpoint.model,
            limit=limit,
            force=force,
            dry_run=dry_run,
            batch_size=batch_size,
            echo=click.echo,
        )
    finally:
        await catalog.close()
        if chat is not None:
            await chat.close()


if __name__ == "__main__":  # pragma: no cover
    main()
