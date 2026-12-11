"""opencg-ingest CLI."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

import click
from opencg_shared import load_config, setup_otel
from opencg_shared.authz import is_valid_classification

from opencg_ingestion.pipeline_runner import IngestionSummary, run_sync
from opencg_ingestion.reextract import reextract_sync
from opencg_ingestion.sources import SourceError, resolve_sources


@click.group()
def main() -> None:
    """openCG ingestion CLI."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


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
def git(
    repo_url: str, max_documents: int | None, max_chunks: int | None, classification: str
) -> None:
    """Ingest a public git repository (clone, walk, embed)."""
    if not is_valid_classification(classification):
        raise click.BadParameter(
            "must be public, internal or confidential:<domain> "
            "(domain: lowercase letters, digits and hyphens)",
            param_hint="--classification",
        )
    cfg = load_config()
    summary = run_sync(
        repo_url,
        cfg,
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
    click.echo(
        f"Ingested {summary.parents} files / {summary.chunks} chunks from {repo_url}{suffix}"
    )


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
        run_source(resolved[name].source, cfg, actor=CLI_ACTOR, use_cursor=not full)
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
def re_extract(source: str | None, since: datetime | None) -> None:
    """Re-run graph extraction over existing text chunks."""
    summary = reextract_sync(load_config(), source=source, since=since)
    click.echo(
        "Re-extract complete: "
        f"succeeded={summary.succeeded} failed={summary.failed} skipped={summary.skipped}"
    )


if __name__ == "__main__":  # pragma: no cover
    main()
