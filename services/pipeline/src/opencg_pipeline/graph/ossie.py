"""Apache Ossie semantic-model documents: parse, validate and map (add-ossie-import, D1, D2, D6).

    plan = plan_import(text)   # OssiePlan, or raises OssieDocumentError
    plan.concepts              # PlannedConcept per dataset, field and metric
    plan.edges                 # PlannedEdge: defined_in, references, uses

Two core versions are read:

- `0.1.1`, the released version: a `semantic_model` array holding one model,
  expressions under `expression.dialects[]`;
- `0.3.0.dev0`, unreleased, as of apache/ossie@b8040d4 (2026-12-10): a flat
  document, expressions under `expression.sql` and `nonportable_dialects`, and
  dataset-scoped metrics.

Only the properties the mapping uses are checked; everything else, including
vendor extensions, is ignored. Expressions are not parsed as SQL: identifier
tokens that resolve to a declared field become `uses` edges, and nothing else
in an expression creates anything.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import yaml

from opencg_pipeline.graph.entitlement import normalise_name

SUPPORTED_VERSIONS = ("0.1.1", "0.3.0.dev0")
MAPPING_VERSION = "ossie-import/v1"
AGENT = f"importer:{MAPPING_VERSION}"
SOURCE = "ossie"

MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_ELEMENTS = 10_000
MAX_ERRORS = 50
MAX_ALIASES = 50
MAX_NAME = 256
MAX_TEXT = 10_000

KIND_MODEL = "Semantic model"
KIND_NAMES = {
    "dataset": "Semantic dataset",
    "field": "Semantic field",
    "metric": "Semantic metric",
}
KIND_DEFINITIONS = {
    KIND_MODEL: "An element of an Apache Ossie semantic model.",
    "Semantic dataset": "A logical dataset (a fact or dimension table) in a semantic model.",
    "Semantic field": "A row-level attribute of a dataset in a semantic model.",
    "Semantic metric": "A quantitative measure defined in a semantic model.",
}

DEFINED_IN = "defined_in"
REFERENCES = "references"
USES = "uses"

_CARDINALITIES = ("ManyToOne", "OneToMany", "OneToOne")
_QUOTED = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"")
_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_.$])[A-Za-z_][A-Za-z0-9_$]*(?:\s*\.\s*[A-Za-z_][A-Za-z0-9_$]*)*"
)


class OssieDocumentError(Exception):
    """The document can't be imported; `code` and `errors` go in the 422 body."""

    def __init__(self, code: str, message: str, errors: list[dict[str, str]] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.errors = (errors or [])[:MAX_ERRORS]


@dataclass(frozen=True)
class PlannedConcept:
    key: str
    name: str
    element: str  # "dataset" | "field" | "metric"
    path: str
    description: str | None = None
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlannedEdge:
    from_key: str
    type: str
    to_key: str
    span: str


@dataclass
class OssiePlan:
    version: str
    model: str
    concepts: list[PlannedConcept] = field(default_factory=list)
    edges: list[PlannedEdge] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def source_uri(self) -> str:
        return f"ossie://{quote(self.model, safe='')}"


# --- Loading -----------------------------------------------------------------


class _NoAliasLoader(yaml.SafeLoader):
    """PyYAML's safe loader, refusing aliases so a small document can't expand."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise yaml.composer.ComposerError(
                None, None, "YAML aliases are not allowed", event.start_mark
            )
        return super().compose_node(parent, index)


def load_document(text: str) -> Any:
    try:
        return yaml.load(text, Loader=_NoAliasLoader)
    except yaml.YAMLError as exc:
        raise OssieDocumentError(
            "invalid_ossie_document",
            "the document is not valid YAML or JSON",
            [{"path": "", "message": _yaml_message(exc)}],
        ) from None


def _yaml_message(exc: yaml.YAMLError) -> str:
    problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
    mark = getattr(exc, "problem_mark", None)
    return f"{problem} (line {mark.line + 1})" if mark is not None else str(problem)


# --- Validation and mapping ---------------------------------------------------


class _Checker:
    def __init__(self) -> None:
        self.errors: list[dict[str, str]] = []
        self.elements = 0

    def error(self, path: str, message: str) -> None:
        self.errors.append({"path": path, "message": message})

    def count(self, n: int = 1) -> None:
        self.elements += n
        if self.elements > MAX_ELEMENTS:
            raise OssieDocumentError(
                "invalid_ossie_document",
                f"the document has more than {MAX_ELEMENTS} elements",
                [{"path": "", "message": f"more than {MAX_ELEMENTS} elements"}],
            )

    def name(self, obj: Mapping[str, Any], path: str, key: str = "name") -> str | None:
        value = obj.get(key)
        if not isinstance(value, str) or not value.strip():
            self.error(f"{path}.{key}", "must be a non-empty string")
            return None
        if len(value) > MAX_NAME:
            self.error(f"{path}.{key}", f"must be at most {MAX_NAME} characters")
            return None
        return value.strip()

    def text(self, obj: Mapping[str, Any], path: str, key: str) -> str | None:
        value = obj.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            self.error(f"{path}.{key}", "must be a string")
            return None
        if len(value) > MAX_TEXT:
            self.error(f"{path}.{key}", f"must be at most {MAX_TEXT} characters")
            return None
        return value.strip() or None

    def items(self, obj: Mapping[str, Any], path: str, key: str) -> list[Any]:
        value = obj.get(key)
        if value is None:
            return []
        if not isinstance(value, list):
            self.error(f"{path}.{key}", "must be a list")
            return []
        return value

    def mapping(self, value: Any, path: str) -> Mapping[str, Any] | None:
        if not isinstance(value, Mapping):
            self.error(path, "must be a mapping")
            return None
        return value

    def aliases(self, obj: Mapping[str, Any], path: str, name: str) -> tuple[str, ...]:
        out: list[str] = []
        display = self.text(obj, path, "display_name")
        if display and len(display) <= MAX_NAME:
            out.append(display)
        context = obj.get("ai_context")
        if isinstance(context, Mapping):
            synonyms = context.get("synonyms")
            if synonyms is not None and not isinstance(synonyms, list):
                self.error(f"{path}.ai_context.synonyms", "must be a list")
            for i, synonym in enumerate(synonyms if isinstance(synonyms, list) else []):
                if not isinstance(synonym, str) or len(synonym) > MAX_NAME:
                    self.error(
                        f"{path}.ai_context.synonyms[{i}]",
                        f"must be a string of at most {MAX_NAME} characters",
                    )
                elif synonym.strip():
                    out.append(synonym.strip())
        key = normalise_name(name)
        seen: dict[str, str] = {}
        for alias in out:
            alias_key = normalise_name(alias)
            if alias_key and alias_key != key:
                seen.setdefault(alias_key, alias)
        return tuple(list(seen.values())[:MAX_ALIASES])


def _model_root(doc: Any) -> tuple[str, Mapping[str, Any]]:
    if not isinstance(doc, Mapping):
        raise OssieDocumentError(
            "invalid_ossie_document",
            "the document must be a mapping",
            [{"path": "", "message": "must be a mapping"}],
        )
    version = doc.get("version")
    if version not in SUPPORTED_VERSIONS:
        raise OssieDocumentError(
            "unsupported_version",
            f"Ossie version {version!r} is not supported; use one of "
            + ", ".join(SUPPORTED_VERSIONS),
            [{"path": "version", "message": "must be one of " + ", ".join(SUPPORTED_VERSIONS)}],
        )
    if version == "0.1.1":
        models = doc.get("semantic_model")
        if not isinstance(models, list) or not models:
            raise OssieDocumentError(
                "invalid_ossie_document",
                "a 0.1.1 document needs a non-empty semantic_model array",
                [{"path": "semantic_model", "message": "must be a non-empty list"}],
            )
        if len(models) > 1:
            raise OssieDocumentError(
                "invalid_ossie_document",
                "the document holds more than one model; split it into one document per model",
                [{"path": "semantic_model", "message": "must hold exactly one model"}],
            )
        if not isinstance(models[0], Mapping):
            raise OssieDocumentError(
                "invalid_ossie_document",
                "the model must be a mapping",
                [{"path": "semantic_model[0]", "message": "must be a mapping"}],
            )
        return version, models[0]
    if "semantic_model" in doc:
        raise OssieDocumentError(
            "invalid_ossie_document",
            "a 0.3.0.dev0 document holds its model at the root, without semantic_model",
            [{"path": "semantic_model", "message": "not allowed in 0.3.0.dev0"}],
        )
    return version, doc


def _primary_expression(version: str, expression: Any) -> str | None:
    """The expression text to read references from (D6); None when there is none."""
    if not isinstance(expression, Mapping):
        return None
    if version == "0.1.1":
        dialects = [d for d in expression.get("dialects") or [] if isinstance(d, Mapping)]
        chosen = next((d for d in dialects if d.get("dialect") == "ANSI_SQL"), None)
        chosen = chosen or (dialects[0] if dialects else None)
        text = chosen.get("expression") if chosen else None
        return text if isinstance(text, str) else None
    sql = expression.get("sql")
    if isinstance(sql, str):
        return sql
    variants = [d for d in expression.get("nonportable_dialects") or [] if isinstance(d, Mapping)]
    text = variants[0].get("expression") if variants else None
    return text if isinstance(text, str) else None


def referenced_fields(
    sql: str,
    *,
    fields: Mapping[str, Mapping[str, str]],
    dataset: str | None,
) -> list[str]:
    """Concept keys of the declared fields `sql` names, in order of first use.

    `fields` maps a lower-cased dataset name to {lower-cased field name: key}.
    A dataset-scoped metric (`dataset` set) names its own fields by one-part
    names; a model-scoped metric names `dataset.field`.
    """
    found: dict[str, None] = {}
    for match in _TOKEN.finditer(_QUOTED.sub(" ", sql)):
        parts = [p.strip().lower() for p in match.group(0).split(".")]
        key = None
        if dataset is not None and len(parts) == 1:
            key = fields.get(dataset.lower(), {}).get(parts[0])
        elif dataset is None and len(parts) == 2:
            key = fields.get(parts[0], {}).get(parts[1])
        if key is not None:
            found.setdefault(key, None)
    return list(found)


def plan_import(text: str) -> OssiePlan:
    """Parse, validate and map one document, or raise `OssieDocumentError`."""
    version, model = _model_root(load_document(text))
    check = _Checker()
    model_name = check.name(model, "model")
    datasets = model.get("datasets")
    if not isinstance(datasets, list) or not datasets:
        check.error("datasets", "must be a non-empty list")
        datasets = []

    concepts: list[PlannedConcept] = []
    edges: list[PlannedEdge] = []
    owners: dict[str, str] = {}  # concept key -> path that claimed it
    dataset_keys: dict[str, str] = {}  # lower-cased dataset name -> concept key
    field_keys: dict[str, dict[str, str]] = {}
    metrics: list[tuple[str, str, Any, str | None]] = []  # key, path, expression, dataset

    def claim(name: str, element: str, path: str, obj: Mapping[str, Any]) -> str | None:
        key = normalise_name(name)
        if key in owners:
            check.error(path, f"maps to the same concept name as {owners[key]}")
            return None
        owners[key] = path
        concepts.append(
            PlannedConcept(
                key=key,
                name=name,
                element=element,
                path=path,
                description=check.text(obj, path, "description"),
                aliases=check.aliases(obj, path, name),
            )
        )
        return key

    for i, raw in enumerate(datasets):
        path = f"datasets[{i}]"
        check.count()
        ds = check.mapping(raw, path)
        if ds is None:
            continue
        name = check.name(ds, path)
        if not isinstance(ds.get("source"), str) or not str(ds.get("source")).strip():
            check.error(f"{path}.source", "must be a non-empty string")
        if name is None:
            continue
        if name.lower() in dataset_keys:
            check.error(f"{path}.name", f"dataset {name!r} is declared twice")
            continue
        ds_key = claim(name, "dataset", f"datasets/{name}", ds)
        if ds_key is None:
            continue
        dataset_keys[name.lower()] = ds_key
        own_fields = field_keys.setdefault(name.lower(), {})
        local: set[str] = set()
        for j, raw_field in enumerate(check.items(ds, path, "fields")):
            fpath = f"{path}.fields[{j}]"
            check.count()
            fd = check.mapping(raw_field, fpath)
            fname = check.name(fd, fpath) if fd is not None else None
            if fd is None or fname is None:
                continue
            if fname.lower() in local:
                check.error(f"{fpath}.name", f"{fname!r} is declared twice in {name!r}")
                continue
            local.add(fname.lower())
            key = claim(f"{name}.{fname}", "field", f"datasets/{name}/fields/{fname}", fd)
            if key is not None:
                own_fields[fname.lower()] = key
                edges.append(
                    PlannedEdge(key, DEFINED_IN, ds_key, f"datasets/{name}/fields/{fname}")
                )
        for j, raw_metric in enumerate(check.items(ds, path, "metrics")):
            mpath = f"{path}.metrics[{j}]"
            check.count()
            md = check.mapping(raw_metric, mpath)
            mname = check.name(md, mpath) if md is not None else None
            if md is None or mname is None:
                continue
            if mname.lower() in local:
                check.error(f"{mpath}.name", f"{mname!r} is declared twice in {name!r}")
                continue
            local.add(mname.lower())
            if not isinstance(md.get("expression"), Mapping):
                check.error(f"{mpath}.expression", "must be a mapping")
            mpath_id = f"datasets/{name}/metrics/{mname}"
            key = claim(f"{name}.{mname}", "metric", mpath_id, md)
            if key is not None:
                edges.append(PlannedEdge(key, DEFINED_IN, ds_key, mpath_id))
                metrics.append((key, mpath_id, md.get("expression"), name))

    for i, raw_metric in enumerate(check.items(model, "model", "metrics")):
        mpath = f"metrics[{i}]"
        check.count()
        md = check.mapping(raw_metric, mpath)
        mname = check.name(md, mpath) if md is not None else None
        if md is None or mname is None:
            continue
        if not isinstance(md.get("expression"), Mapping):
            check.error(f"{mpath}.expression", "must be a mapping")
        key = claim(mname, "metric", f"metrics/{mname}", md)
        if key is not None:
            metrics.append((key, f"metrics/{mname}", md.get("expression"), None))

    relationships = check.items(model, "model", "relationships")
    rel_names: set[str] = set()
    for i, raw_rel in enumerate(relationships):
        rpath = f"relationships[{i}]"
        check.count()
        rel = check.mapping(raw_rel, rpath)
        if rel is None:
            continue
        rname = check.name(rel, rpath)
        ends = {}
        for end in ("from", "to"):
            target = check.name(rel, rpath, end)
            if target is not None and target.lower() not in dataset_keys:
                check.error(f"{rpath}.{end}", f"names no declared dataset ({target!r})")
            elif target is not None:
                ends[end] = dataset_keys[target.lower()]
        columns = []
        for key in ("from_columns", "to_columns"):
            value = rel.get(key)
            if (
                not isinstance(value, list)
                or not value
                or not all(isinstance(c, str) and c for c in value)
            ):
                check.error(f"{rpath}.{key}", "must be a non-empty list of field names")
                value = None
            columns.append(value)
        if columns[0] is not None and columns[1] is not None and len(columns[0]) != len(columns[1]):
            check.error(rpath, "from_columns and to_columns must have the same length")
        cardinality = rel.get("cardinality")
        if cardinality is not None and cardinality not in _CARDINALITIES:
            check.error(f"{rpath}.cardinality", "must be one of " + ", ".join(_CARDINALITIES))
        if rname is not None:
            if rname.lower() in rel_names:
                check.error(f"{rpath}.name", f"relationship {rname!r} is declared twice")
                continue
            rel_names.add(rname.lower())
        if rname is None or len(ends) != 2:
            continue
        many, one = (
            (ends["to"], ends["from"])
            if cardinality == "OneToMany"
            else (
                ends["from"],
                ends["to"],
            )
        )
        edges.append(PlannedEdge(many, REFERENCES, one, f"relationships/{rname}"))

    if model_name is None or check.errors:
        raise OssieDocumentError(
            "invalid_ossie_document",
            f"the document has {len(check.errors)} problem(s)",
            check.errors,
        )

    for key, mpath, expression, dataset in metrics:
        sql = _primary_expression(version, expression)
        for target in referenced_fields(sql or "", fields=field_keys, dataset=dataset):
            edges.append(PlannedEdge(key, USES, target, mpath))

    return OssiePlan(
        version=version,
        model=model_name,
        concepts=concepts,
        edges=edges,
        counts={
            "datasets": sum(1 for c in concepts if c.element == "dataset"),
            "fields": sum(1 for c in concepts if c.element == "field"),
            "metrics": sum(1 for c in concepts if c.element == "metric"),
            "relationships": len(rel_names),
        },
    )
