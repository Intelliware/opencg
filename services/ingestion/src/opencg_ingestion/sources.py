"""Configured sources: startup resolution, secrets, redaction, fingerprint, classification.

See add-connector-framework design D2 (sources), D3 (secrets), D4 (fingerprint)
and D5 (classification).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from opencg_shared.config import IngestionSourceCfg, openCGConfig
from pydantic import ValidationError

from opencg_ingestion.connectors.base import Connector, Secrets, valid_prefix
from opencg_ingestion.connectors.registry import CONNECTORS

REDACTED = "***"
MIN_REDACT_LENGTH = 4


class SourceError(ValueError):
    """A configured source can't be used; the message names the source and field."""


class SecretError(RuntimeError):
    """A referenced secret can't be read; the message never holds a value."""


@dataclass(frozen=True)
class ResolvedSource:
    source: IngestionSourceCfg
    connector: type[Connector]
    prefix: str


def resolve_sources(cfg: openCGConfig) -> dict[str, ResolvedSource]:
    """Check every configured source against its connector; raise `SourceError` on the first bad one."""
    resolved: dict[str, ResolvedSource] = {}
    for source in cfg.ingestion.sources:
        resolved[source.name] = _resolve(source)
    _check_prefixes(list(resolved.values()))
    return resolved


def _resolve(source: IngestionSourceCfg) -> ResolvedSource:
    def fail(field: str, problem: str) -> SourceError:
        return SourceError(f"source {source.name!r}: {field}: {problem}")

    connector = CONNECTORS.get(source.connector)
    if connector is None:
        known = ", ".join(sorted(CONNECTORS))
        raise fail("connector", f"unknown connector {source.connector!r} (known: {known})")
    try:
        connector.options_model.model_validate(source.options)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise fail(f"options.{where}" if where else "options", first["msg"]) from None
    missing = sorted(connector.secret_names - set(source.secrets))
    if missing:
        raise fail(f"secrets.{missing[0]}", f"the {source.connector} connector needs this secret")
    try:
        connector.validate_source(source)
    except ValueError as exc:
        raise SourceError(f"source {source.name!r}: {exc}") from None
    prefix = connector.uri_prefix_for(source)
    if not valid_prefix(connector.name, prefix):
        raise fail("options", f"gives the URI prefix {prefix!r}, which names nothing")
    return ResolvedSource(source=source, connector=connector, prefix=prefix)


def _check_prefixes(resolved: list[ResolvedSource]) -> None:
    for i, a in enumerate(resolved):
        for b in resolved[i + 1 :]:
            if a.prefix.startswith(b.prefix) or b.prefix.startswith(a.prefix):
                raise SourceError(
                    f"sources {a.source.name!r} and {b.source.name!r}: their URIs overlap "
                    f"({a.prefix!r}, {b.prefix!r}); each source needs its own"
                )


def resolve_secrets(source: IngestionSourceCfg) -> Secrets:
    """Read every referenced secret now, so rotated values are picked up per run."""
    values: dict[str, str] = {}
    for name, ref in source.secrets.items():
        if ref.env is not None:
            value = os.environ.get(ref.env)
            if value is None:
                raise SecretError(f"secret {name!r}: environment variable {ref.env} is not set")
        else:
            try:
                value = Path(ref.file).read_text(encoding="utf-8").rstrip("\r\n")
            except OSError as exc:
                raise SecretError(
                    f"secret {name!r}: cannot read file {ref.file} ({exc.strerror})"
                ) from None
            except UnicodeDecodeError:
                raise SecretError(f"secret {name!r}: file {ref.file} is not UTF-8 text") from None
        values[name] = value
    return Secrets(values)


def redactions(
    secrets: Secrets | None, connector: type[Connector] | None, source: IngestionSourceCfg | None
) -> dict[str, str]:
    """Text to replace in a run's errors: secret values, and a configured source's options."""
    out: dict[str, str] = {}
    if connector is not None and source is not None:
        out.update(connector.sensitive_strings(source))
    for value in secrets.values() if secrets else []:
        if len(value) >= MIN_REDACT_LENGTH:
            out[value] = REDACTED
    return out


def redact(text: str, replacements: dict[str, str]) -> str:
    # One pass, longest first: a value containing another is replaced whole, and
    # no placeholder is rescanned.
    keys = sorted((k for k in replacements if len(k) >= MIN_REDACT_LENGTH), key=len, reverse=True)
    if not keys:
        return text
    pattern = re.compile("|".join(re.escape(k) for k in keys))
    return pattern.sub(lambda match: replacements[match.group(0)], text)


def settings_fingerprint(source: IngestionSourceCfg, cfg: openCGConfig) -> str:
    """What a full re-sync depends on (D2). Never secrets, schedule or retry."""
    profile = cfg.embeddings.profile
    payload = {
        "connector": source.connector,
        "options": source.options,
        "classification": source.classification,
        "classification_map": source.classification_map,
        "force_text": source.force_text,
        "embedding_model": cfg.ollama.embedding_model,
        "profile": profile.name,
        "document_fingerprint": profile.document_fingerprint,
        "document_profile": cfg.retrieval.basics.document_profile,
    }
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def resolve_classification(source: IngestionSourceCfg, key: str | None) -> str | None:
    """The document's classification, or `None` to skip it (an unmapped key)."""
    if not source.classification_map:
        return source.classification
    if key is None:
        return None
    return source.classification_map.get(key)
