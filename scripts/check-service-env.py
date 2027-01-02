#!/usr/bin/env python3
"""Check that compose gives each openCG service exactly the settings its code reads.

Run by `make check-service-env` (part of `make ci-static` and the CI `static`
job). It reads the committed compose files, `.env.example`,
`.env.keycloak.example` and the services' source, never `.env` or
`.env.keycloak`, and needs no Docker. Prints one line per problem and exits 1
if any.

What a service reads comes from its code:
- Node services (mcp-server, admin-ui): every complete UPPER_SNAKE name in
  `src/` (tests, stories and `test-*.ts` helpers excluded; block and whole-line
  comments removed) written as a whole quoted string or read as `env.NAME` /
  `process.env.NAME`;
- Python services (pipeline, ingestion): the first-party modules reachable by
  import from the service's entry points; in them, every quoted UPPER_SNAKE
  name, plus the
  `OPENCG__<SECTION>__<KEY>` override of every `opencg.yaml` setting read
  through a variable named `cfg` or through `load_config()`, found by walking
  the `openCGConfig` model; `cfg.endpoint_for("<capability>")` reads that
  capability's provider settings.

Rules, for each openCG service:
- no service in any compose file has `env_file`;
- every key in its `environment:` (base file or overlay) is a setting it reads
  (`OPENCG__<SETTING>__<ID>__<FIELD>` counts as a read of a `dict[str, Model]`
  setting, such as `providers.chat_models`, whose entry IDs are the operator's);
- every `OPENCG__*` / `OTEL_*` setting it reads, and the wiring REQUIRED_WIRING
  lists for it, is a key in the base file;
- no name from `.env.keycloak.example` is in its `environment:`;
- a Python module holds `openCGConfig` only in a variable named `cfg` (also
  when it takes it from `cfg` or `....cfg`), and
  reads only configuration paths the model defines (or CONFIG_METHODS lists),
  and passes `cfg.endpoint_for` a literal capability.
And for `.env.example`: every name it assigns, active or commented out,
reaches a service, a compose substitution or a host-side reader (HOST_ONLY).

Usage:
    uv run --package opencg-shared python scripts/check-service-env.py [ROOT]
"""

from __future__ import annotations

import io
import re
import sys
import tokenize
import types
import typing
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent

COMPOSE_DIR = Path("infra/compose")
BASE_COMPOSE = COMPOSE_DIR / "docker-compose.yml"
ENV_EXAMPLE = Path(".env.example")
KEYCLOAK_EXAMPLE = Path(".env.keycloak.example")

# File-watcher settings the hot-reload overlay gives the services; their code never
# reads them (uvicorn, Next.js and tsx do). Allowed in that overlay only.
OVERLAY_ALLOWED = {
    "docker-compose.hot-reload.yml": frozenset(
        {"WATCHFILES_FORCE_POLLING", "WATCHPACK_POLLING", "CHOKIDAR_USEPOLLING"}
    ),
}

PY_PACKAGES = {
    "opencg_shared": Path("packages/shared-py/src/opencg_shared"),
    "opencg_pipeline": Path("services/pipeline/src/opencg_pipeline"),
    "opencg_ingestion": Path("services/ingestion/src/opencg_ingestion"),
    "opencg_projector": Path("services/projector/src/opencg_projector"),
}


@dataclass(frozen=True)
class PythonService:
    entries: tuple[str, ...]
    # Modules the import scan reaches only through a lazy import the service never
    # runs (config.py's authz import), so their settings aren't the service's.
    skip: tuple[str, ...] = ()


@dataclass(frozen=True)
class NodeService:
    src: Path


SERVICES: dict[str, PythonService | NodeService] = {
    "pipeline": PythonService(entries=("opencg_pipeline.app",)),
    # The CLI runs in the same container (`docker compose exec ingestion ...`).
    "ingestion": PythonService(entries=("opencg_ingestion.server", "opencg_ingestion.cli")),
    "projector": PythonService(entries=("opencg_projector.app",), skip=("opencg_shared.authz",)),
    "mcp-server": NodeService(src=Path("services/mcp-server/src")),
    "admin-ui": NodeService(src=Path("services/admin-ui/src")),
}

# openCGConfig methods that read settings on the caller's behalf.
CONFIG_METHODS = {
    # Checks the tenant against the list before acting for it.
    "for_tenant": ("tenancy.tenants",),
    "embeddings_endpoint": (
        "ollama.base_url",
        "ollama.embedding_model",
        "ollama.api_key",
        "providers.embeddings.provider",
    ),
    # Only whether a chat block exists; the API key alone never creates one, so it
    # stays with ingestion.
    "warn_if_chat_unset": (
        "providers.chat.provider",
        "providers.chat.base_url",
        "providers.chat.model",
    ),
}

# Fixed container wiring a service can't start without, which no image sets.
REQUIRED_WIRING = {
    "ingestion": ("PROMETHEUS_MULTIPROC_DIR",),  # its compose command clears this directory
}

# `.env.example` names read on the host, not by any container, and where.
HOST_ONLY = {
    "ANTHROPIC_API_KEY": Path("bench/src"),
    "SMOKE_CHAT_MODE": Path("tests/smoke/run.sh"),
    "SMOKE_TIMEOUT_SECONDS": Path("tests/smoke/run.sh"),
}

SETTING = re.compile(r"(?:OPENCG__|OTEL_)[A-Z0-9_]*[A-Z0-9]")
UPPER_SNAKE = r"[A-Z][A-Z0-9]*(?:_+[A-Z0-9]+)+"
PY_QUOTED = re.compile(rf"""(["'])({UPPER_SNAKE})\1""")
TS_QUOTED = re.compile(rf"""(["'`])({UPPER_SNAKE})\1""")
TS_ENV_READ = re.compile(rf"\b(?:process\.env|env)\.({UPPER_SNAKE})\b")
CFG_PATH = re.compile(
    r"(?:\bcfg|\bload_config\([^()]*\))\.([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*)"
)
ENDPOINT_FOR_CALL = re.compile(r"\bcfg\.endpoint_for\(")
ENDPOINT_FOR = re.compile(r"""\bcfg\.endpoint_for\(\s*(["'])([a-z_]+)\1\s*\)""")
CFG_BINDING = re.compile(
    r"\b(\w+)\s*(?::\s*openCGConfig\b"
    r"|=\s*(?:load_config\([^()]*\)|(?:[\w.]+\.)?cfg)[ \t]*(?:#[^\n]*)?$)",
    re.M,
)
TS_COMMENT = re.compile(r"/\*.*?\*/|^[ \t]*//[^\n]*", re.S | re.M)
FROM_IMPORT = re.compile(
    r"^[ \t]*from[ \t]+(opencg_\w+(?:\.\w+)*)[ \t]+import[ \t]+(\([^)]*\)|[^\n]+)", re.M
)
PLAIN_IMPORT = re.compile(r"^[ \t]*import[ \t]+(opencg_\w+(?:\.\w+)*)", re.M)
ENV_ASSIGNMENT = re.compile(r"^[ \t]*(?:#[ \t]*)?(?:export[ \t]+)?([A-Z_][A-Z0-9_]*)[ \t]*=", re.M)
SUBSTITUTION = re.compile(r"(?<!\$)\$(?:\{([A-Za-z_]\w*)|([A-Za-z_]\w*))")
NODE_SOURCE = re.compile(r"\.(?:ts|tsx|mts|cts|js|mjs)$")
NODE_TEST = re.compile(r"(?:\.test\.|\.spec\.|\.stories\.)|(?:^|/)test-[^/]*$")


class CheckError(Exception):
    pass


# --- compose ----------------------------------------------------------------------------


def compose_files(root: Path) -> list[Path]:
    base = root / BASE_COMPOSE
    overlays = sorted(p for p in (root / COMPOSE_DIR).glob("docker-compose.*.yml"))
    return [base, *overlays]


def environment_keys(service: dict) -> list[str]:
    env = service.get("environment") or {}
    if isinstance(env, dict):
        return [str(k) for k in env]
    return [str(item).split("=", 1)[0] for item in env]


class ComposeLoader(yaml.SafeLoader):
    """SafeLoader that also reads Compose's `!reset` and `!override` tags (v2.24.0+)."""


def _tagged(loader: yaml.SafeLoader, node: yaml.Node) -> object:
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node) if node.value else None


ComposeLoader.add_constructor("!reset", _tagged)
ComposeLoader.add_constructor("!override", _tagged)


def load_compose(path: Path) -> dict:
    data = yaml.load(path.read_text(), Loader=ComposeLoader) or {}
    return data.get("services") or {}


def duplicate_keys(path: Path) -> list[tuple[str, int]]:
    """`(key, line)` for each key repeated in one mapping.

    PyYAML keeps the last value without a word, while Docker Compose refuses
    the file, so a repeated setting would pass this check and break `up`.
    """
    found: list[tuple[str, int]] = []

    class Loader(ComposeLoader):
        pass

    def mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
        seen: set[object] = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = loader.construct_object(key_node)
            if key in seen:
                found.append((str(key), key_node.start_mark.line + 1))
            seen.add(key)
        return yaml.SafeLoader.construct_mapping(loader, node, deep)

    Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    yaml.load(path.read_text(), Loader=Loader)
    return found


# --- what a service reads ------------------------------------------------------------------


def _unwrap(annotation):
    """`X | None` -> X; leaves other annotations alone."""
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation


def _is_model(annotation) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


def _leaves(annotation, prefix: tuple[str, ...]) -> set[str]:
    annotation = _unwrap(annotation)
    if _is_model(annotation):
        out: set[str] = set()
        for name, field in annotation.model_fields.items():
            out |= _leaves(field.annotation, (*prefix, name))
        return out
    if typing.get_origin(annotation) is list:
        (item,) = typing.get_args(annotation) or (str,)
        if _is_model(_unwrap(item)):
            return set()  # a list of objects can't be set from the environment
    return {"OPENCG__" + "__".join(p.upper() for p in prefix)}


def dict_entry_prefixes(
    model: type[BaseModel], prefix: tuple[str, ...] = ()
) -> dict[str, set[str]]:
    """Settings that are `dict[str, Model]` fields -> the upper-case field names of an entry.

    The loader nests `OPENCG__<SETTING>__<ID>__<FIELD>` into such a dict, so those
    per-entry keys are reads of the setting even though the IDs are the operator's.
    """
    out: dict[str, set[str]] = {}
    for name, field in model.model_fields.items():
        annotation = _unwrap(field.annotation)
        path = (*prefix, name)
        if _is_model(annotation):
            out |= dict_entry_prefixes(annotation, path)
        elif typing.get_origin(annotation) is dict:
            args = typing.get_args(annotation)
            if len(args) == 2 and _is_model(_unwrap(args[1])):
                setting = "OPENCG__" + "__".join(p.upper() for p in path)
                out[setting] = {f.upper() for f in _unwrap(args[1]).model_fields}
    return out


def is_dict_entry_key(key: str, reads: set[str], entries: dict[str, set[str]]) -> bool:
    """`<SETTING>__<ID>__<FIELD>` for a dict-of-models setting the service reads."""
    for setting, fields in entries.items():
        if setting in reads and key.startswith(setting + "__"):
            _, _, field = key[len(setting) + 2 :].partition("__")
            if field in fields:
                return True
    return False


def config_path_settings(path: str, model: type[BaseModel]) -> set[str]:
    """The OPENCG__ settings read by `cfg.<path>`. Raises CheckError for an unknown path."""
    segments = path.split(".")
    if segments[0] in CONFIG_METHODS:
        out: set[str] = set()
        for listed in CONFIG_METHODS[segments[0]]:
            out |= config_path_settings(listed, model)
        return out
    annotation: object = model
    consumed: list[str] = []
    for segment in segments:
        node = _unwrap(annotation)
        if not _is_model(node):
            break  # a leaf's own attributes (str.rstrip, ...)
        if segment in node.model_fields:
            consumed.append(segment)
            annotation = node.model_fields[segment].annotation
            continue
        if consumed and hasattr(node, segment):
            break  # a property or method of a sub-model reads that sub-model
        raise CheckError(".".join([*consumed, segment]))
    return _leaves(annotation, tuple(consumed))


def _module_file(root: Path, module: str) -> Path | None:
    package, *rest = module.split(".")
    base = root / PY_PACKAGES[package]
    target = base.joinpath(*rest)
    for candidate in (target.with_suffix(".py"), target / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def _parents(module: str) -> list[str]:
    parts = module.split(".")
    return [".".join(parts[:i]) for i in range(1, len(parts))]


def python_modules(root: Path, entries: tuple[str, ...], skip: tuple[str, ...] = ()) -> list[Path]:
    """First-party modules reachable by import from the entry points."""
    seen: set[str] = set()
    files: list[Path] = []
    todo = list(entries)
    while todo:
        module = todo.pop()
        if module in seen or module in skip or module.split(".")[0] not in PY_PACKAGES:
            continue
        seen.add(module)
        path = _module_file(root, module)
        if path is None:
            continue
        files.append(path)
        todo.extend(_parents(module))
        text = path.read_text()
        for match in FROM_IMPORT.finditer(text):
            base = match.group(1)
            todo.append(base)
            names = re.sub(r"#[^\n]*", "", match.group(2)).strip("() \n")
            for item in names.split(","):
                words = item.split()
                if words and words[0].isidentifier():
                    todo.append(f"{base}.{words[0]}")
        todo.extend(m.group(1) for m in PLAIN_IMPORT.finditer(text))
    return sorted(set(files))


@dataclass
class Reads:
    names: set[str]
    problems: list[str]


def endpoint_for_settings(capability: str, model: type[BaseModel]) -> set[str]:
    """The OPENCG__ settings read by `cfg.endpoint_for("<capability>")`."""
    if capability == "embeddings":
        return config_path_settings("embeddings_endpoint", model)
    return config_path_settings(f"providers.{capability}", model)


def strip_python_comments(text: str) -> str:
    """The source with every `#` comment blanked out (strings are kept)."""
    lines = text.splitlines(keepends=True)
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError):
        return text
    for token in reversed(tokens):
        if token.type == tokenize.COMMENT:
            (row, start), (_, end) = token.start, token.end
            line = lines[row - 1]
            lines[row - 1] = line[:start] + line[end:]
    return "".join(lines)


def python_reads(root: Path, service: PythonService, model: type[BaseModel]) -> Reads:
    names: set[str] = set()
    problems: list[str] = []
    for path in python_modules(root, service.entries, service.skip):
        rel = path.relative_to(root)
        text = strip_python_comments(path.read_text())
        names |= {m.group(2) for m in PY_QUOTED.finditer(text)}
        for match in CFG_BINDING.finditer(text):
            if match.group(1) != "cfg":
                problems.append(
                    f"{rel}: holds the configuration in `{match.group(1)}`; name it `cfg` "
                    "so check-service-env can see which settings it reads"
                )
        literal = list(ENDPOINT_FOR.finditer(text))
        if len(literal) != len(ENDPOINT_FOR_CALL.findall(text)):
            problems.append(
                f"{rel}: calls cfg.endpoint_for without a literal capability; pass one "
                "so check-service-env can see which settings it reads"
            )
        for match in literal:
            try:
                names |= endpoint_for_settings(match.group(2), model)
            except CheckError as exc:
                problems.append(f"{rel}: cfg.endpoint_for({match.group(2)!r}) reads {exc}")
        for match in CFG_PATH.finditer(text):
            if match.group(1) == "endpoint_for":
                continue
            try:
                names |= config_path_settings(match.group(1), model)
            except CheckError as exc:
                problems.append(
                    f"{rel}: reads cfg.{exc}, which openCGConfig doesn't define; if it is a "
                    "method that reads settings, add it to CONFIG_METHODS in this script"
                )
    return Reads(names, problems)


def node_reads(root: Path, service: NodeService) -> Reads:
    names: set[str] = set()
    for path in sorted((root / service.src).rglob("*")):
        rel = path.relative_to(root / service.src).as_posix()
        if not path.is_file() or not NODE_SOURCE.search(rel) or NODE_TEST.search(rel):
            continue
        text = TS_COMMENT.sub("", path.read_text())
        names |= {m.group(2) for m in TS_QUOTED.finditer(text)}
        names |= {m.group(1) for m in TS_ENV_READ.finditer(text)}
    return Reads(names, [])


# --- env templates ----------------------------------------------------------------------------


def assigned_names(path: Path, *, commented: bool) -> list[str]:
    names = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith("#") and not commented:
            continue
        match = ENV_ASSIGNMENT.match(line)
        if match:
            names.append(match.group(1))
    return list(dict.fromkeys(names))


# --- the check --------------------------------------------------------------------------------


def check(root: Path) -> list[str]:
    from opencg_shared.config import openCGConfig

    problems: list[str] = []
    refused = set(assigned_names(root / KEYCLOAK_EXAMPLE, commented=False))
    files = compose_files(root)
    composes = {path: load_compose(path) for path in files}
    base = composes[root / BASE_COMPOSE]

    for path, services in composes.items():
        rel = path.relative_to(root)
        for key, line in duplicate_keys(path):
            problems.append(
                f"{rel}:{line}: `{key}` is defined twice in one mapping; Docker Compose "
                "refuses the file"
            )
        for name, service in services.items():
            if isinstance(service, dict) and "env_file" in service:
                problems.append(
                    f"{rel}: service `{name}` has env_file; list the settings it reads under "
                    "environment: instead"
                )

    entries = dict_entry_prefixes(openCGConfig)
    for name, spec in SERVICES.items():
        if name not in base:
            problems.append(f"{BASE_COMPOSE}: no service `{name}`")
            continue
        reads = (
            python_reads(root, spec, openCGConfig)
            if isinstance(spec, PythonService)
            else node_reads(root, spec)
        )
        problems += reads.problems
        base_keys = set(environment_keys(base[name]))
        for path, services in composes.items():
            rel = path.relative_to(root)
            keys = environment_keys(services.get(name) or {})
            for key in keys:
                if key in refused:
                    problems.append(
                        f"{rel}: `{name}` is given {key}, a bundled Keycloak secret from "
                        f"{KEYCLOAK_EXAMPLE}; no openCG service may receive it"
                    )
                elif (
                    key not in reads.names
                    and key not in OVERLAY_ALLOWED.get(path.name, ())
                    and not is_dict_entry_key(key, reads.names, entries)
                ):
                    problems.append(
                        f"{rel}: `{name}` is given {key}, which its code doesn't read; "
                        "remove it from the service's environment:"
                    )
        wiring = set(REQUIRED_WIRING.get(name, ()))
        for key in sorted((reads.names | wiring) - refused - base_keys):
            if SETTING.fullmatch(key) or key in wiring:
                problems.append(
                    f"{BASE_COMPOSE}: `{name}` reads {key} but isn't given it; add `{key}:` "
                    "to the service's environment:"
                )

    given = {
        key
        for services in composes.values()
        for service in services.values()
        for key in environment_keys(service or {})
    }
    substituted = set()
    for path in files:
        text = "\n".join(
            line for line in path.read_text().splitlines() if not line.lstrip().startswith("#")
        )
        for match in SUBSTITUTION.finditer(text):
            substituted.add(match.group(1) or match.group(2))
    for key in assigned_names(root / ENV_EXAMPLE, commented=True):
        if key in given or key in substituted:
            continue
        reader = HOST_ONLY.get(key)
        if reader is not None and _mentions(root / reader, key):
            continue
        problems.append(
            f"{ENV_EXAMPLE}: {key} reaches no service, compose substitution or host-side "
            "reader; remove the line, or give it to the service that reads it"
        )
    return list(dict.fromkeys(problems))


def _mentions(path: Path, name: str) -> bool:
    files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())
    return any(name in f.read_text(errors="ignore") for f in files)


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else ROOT
    problems = check(root)
    for problem in problems:
        print(problem)
    if problems:
        print(f"✗ {len(problems)} problem(s) with the services' settings", file=sys.stderr)
        return 1
    print("✓ each openCG service is given exactly the settings its code reads")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
