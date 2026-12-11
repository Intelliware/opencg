"""Unit tests for scripts/check-service-env.py (run by `make test-scripts`).

The read-set tests run against small synthetic source trees; the rule tests run
the whole check against a throwaway copy of the files it reads (the compose
files, the two env templates, the services' sources and the host-side readers).
Nothing here starts Docker or reads a real `.env`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from opencg_shared.config import openCGConfig

SCRIPTS = Path(__file__).resolve().parent.parent
REPO = SCRIPTS.parent


def _load():
    spec = importlib.util.spec_from_file_location(
        "check_service_env", SCRIPTS / "check-service-env.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while loading
    spec.loader.exec_module(module)
    return module


cse = _load()


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


# --- configuration paths ---------------------------------------------------------------------


PROFILE = {
    "OPENCG__EMBEDDINGS__PROFILE__NAME",
    "OPENCG__EMBEDDINGS__PROFILE__QUERY_PREFIX",
    "OPENCG__EMBEDDINGS__PROFILE__DOCUMENT_PREFIX",
    "OPENCG__EMBEDDINGS__PROFILE__DOCUMENT_TEMPLATE",
}


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("ingestion.git.local_roots", {"OPENCG__INGESTION__GIT__LOCAL_ROOTS"}),
        ("tenant", {"OPENCG__TENANT"}),
        ("postgres.url.rstrip", {"OPENCG__POSTGRES__URL"}),  # a leaf's own attribute
        (
            "providers.chat",  # an optional sub-model: every leaf under it
            {
                "OPENCG__PROVIDERS__CHAT__PROVIDER",
                "OPENCG__PROVIDERS__CHAT__BASE_URL",
                "OPENCG__PROVIDERS__CHAT__MODEL",
                "OPENCG__PROVIDERS__CHAT__API_KEY",
            },
        ),
        ("embeddings.profile.document_fingerprint", PROFILE),  # a property reads its model
        ("identity.roles", {"OPENCG__IDENTITY__ROLES"}),  # a list of strings is one setting
        ("observability.pricing", set()),  # a list of objects can't be set
        (
            "embeddings_endpoint",
            {
                "OPENCG__OLLAMA__BASE_URL",
                "OPENCG__OLLAMA__EMBEDDING_MODEL",
                "OPENCG__OLLAMA__API_KEY",
                "OPENCG__PROVIDERS__EMBEDDINGS__PROVIDER",
            },
        ),
    ],
)
def test_config_paths(path: str, expected: set[str]) -> None:
    assert cse.config_path_settings(path, openCGConfig) == expected


@pytest.mark.parametrize(
    ("path", "unknown"),
    [
        ("providers.rerank", "providers.rerank"),
        ("nope", "nope"),
        ("chat_endpoint", "chat_endpoint"),  # a top-level method not in CONFIG_METHODS
        ("retrieval.basics.nope", "retrieval.basics.nope"),
    ],
)
def test_unknown_config_paths(path: str, unknown: str) -> None:
    with pytest.raises(cse.CheckError) as exc:
        cse.config_path_settings(path, openCGConfig)
    assert str(exc.value) == unknown


# --- compose parsing ---------------------------------------------------------------------------


def test_merge_keys_and_list_form(tmp_path: Path) -> None:
    # PyYAML's safe loader applies `<<` merges, a single mapping or a list of them.
    path = write(
        tmp_path,
        "c.yml",
        "x-a: &a\n  A_ONE: x\nx-b: &b\n  B_TWO:\n"
        "services:\n"
        "  one:\n    environment:\n      <<: *a\n      OWN_KEY: y\n"
        "  two:\n    environment:\n      <<: [*a, *b]\n"
        "  three:\n    environment:\n      - LIST_SET=1\n      - LIST_BARE\n",
    )
    services = cse.load_compose(path)
    assert cse.environment_keys(services["one"]) == ["A_ONE", "OWN_KEY"]
    assert sorted(cse.environment_keys(services["two"])) == ["A_ONE", "B_TWO"]
    assert cse.environment_keys(services["three"]) == ["LIST_SET", "LIST_BARE"]


def test_assigned_names(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        ".env.example",
        "ACTIVE_ONE=1\n"
        "export EXPORTED_ONE=2\n"
        "# COMMENTED_ONE=3\n"
        "#   SPACED_ONE = 4\n"
        "# Set PROSE_ONE=5 only when asked.\n"
        "ACTIVE_ONE=again\n",
    )
    assert cse.assigned_names(path, commented=True) == [
        "ACTIVE_ONE",
        "EXPORTED_ONE",
        "COMMENTED_ONE",
        "SPACED_ONE",
    ]
    assert cse.assigned_names(path, commented=False) == ["ACTIVE_ONE", "EXPORTED_ONE"]


# --- what Node services read ---------------------------------------------------------------------


def node_names(root: Path) -> set[str]:
    return cse.node_reads(root, cse.NodeService(src=Path("src"))).names


def test_node_reads(tmp_path: Path) -> None:
    write(
        tmp_path,
        "src/lib/config.ts",
        'const a = str(env, "OPENCG__QUOTED__READ");\n'
        "const b = process.env.OPENCG__PROCESS__READ;\n"
        "const c = env.OTEL_PROPERTY_READ;\n"
        "const d = env[`OPENCG__BACKTICK__READ`];\n",
    )
    assert node_names(tmp_path) == {
        "OPENCG__QUOTED__READ",
        "OPENCG__PROCESS__READ",
        "OTEL_PROPERTY_READ",
        "OPENCG__BACKTICK__READ",
    }


def test_node_mentions_that_are_not_reads(tmp_path: Path) -> None:
    write(
        tmp_path,
        "src/lib/config.ts",
        'throw new Error("OPENCG__IN_MESSAGE must be set");\n'
        "const m = `OPENCG__IN_TEMPLATE is ${x}`;\n"
        'const prefixes = ["OPENCG__", "KC_", "OTEL_"];\n'
        "/** Reads `OPENCG__IN_BLOCK_COMMENT`. */\n"
        '  // see "OPENCG__IN_LINE_COMMENT"\n'
        'export const url = "http://pipeline:8000";\n',
    )
    assert node_names(tmp_path) == set()


@pytest.mark.parametrize(
    "rel",
    ["src/lib/new.test.ts", "src/components/New.stories.tsx", "src/test-idp.ts", "src/x.spec.ts"],
)
def test_node_tests_stories_and_helpers_are_skipped(tmp_path: Path, rel: str) -> None:
    write(tmp_path, rel, 'vi.stubEnv("OPENCG__TEST__ONLY", "x");\n')
    assert node_names(tmp_path) == set()


# --- what Python services read ---------------------------------------------------------------------


def py_tree(root: Path, files: dict[str, str]) -> None:
    for rel in cse.PY_PACKAGES.values():
        write(root, f"{rel}/__init__.py", "")
    for rel, text in files.items():
        write(root, rel, text)


PIPE = "services/pipeline/src/opencg_pipeline"
SHARED = "packages/shared-py/src/opencg_shared"


def pipeline_reads(root: Path):
    return cse.python_reads(root, cse.PythonService(entries=("opencg_pipeline.app",)), openCGConfig)


def test_python_reads_follow_imports(tmp_path: Path) -> None:
    py_tree(
        tmp_path,
        {
            f"{PIPE}/app.py": "from opencg_pipeline.stages import (\n    one,  # comment\n    two as t,\n)\n"
            "import opencg_shared.authz\n"
            "def f():\n    from opencg_pipeline.lazy import thing\n",
            f"{PIPE}/stages/__init__.py": 'X = "OPENCG__STAGES__INIT"\n',
            f"{PIPE}/stages/one.py": 'X = os.environ.get("OPENCG__STAGE__ONE")\n',
            f"{PIPE}/stages/two.py": "X = os.environ['OPENCG__STAGE__TWO']\n",
            f"{PIPE}/lazy.py": 'X = "PROMETHEUS_MULTIPROC_DIR"\n',
            f"{PIPE}/unused.py": 'X = "OPENCG__NOT__IMPORTED"\n',
            f"{SHARED}/authz.py": 'X = "OPENCG__OPA__URL"\n',
        },
    )
    reads = pipeline_reads(tmp_path)
    assert reads.problems == []
    assert reads.names == {
        "OPENCG__STAGES__INIT",
        "OPENCG__STAGE__ONE",
        "OPENCG__STAGE__TWO",
        "PROMETHEUS_MULTIPROC_DIR",
        "OPENCG__OPA__URL",
    }


def test_python_config_paths_are_reads(tmp_path: Path) -> None:
    py_tree(
        tmp_path,
        {
            f"{PIPE}/app.py": "def f(cfg):\n"
            "    a = cfg.ingestion.git.local_roots\n"
            "    b = request.app.state.cfg.tenant\n"
            "    c = load_config().qdrant.url\n",
        },
    )
    assert pipeline_reads(tmp_path).names == {
        "OPENCG__INGESTION__GIT__LOCAL_ROOTS",
        "OPENCG__TENANT",
        "OPENCG__QDRANT__URL",
    }


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("settings = load_config()", "settings"),
        ("def f(config: openCGConfig) -> None: ...", "config"),
        ("conf = request.app.state.cfg", "conf"),
        ("c = cfg", "c"),
    ],
)
def test_python_config_must_be_named_cfg(tmp_path: Path, line: str, name: str) -> None:
    py_tree(tmp_path, {f"{PIPE}/app.py": line + "\n"})
    problems = pipeline_reads(tmp_path).problems
    assert len(problems) == 1
    assert f"{PIPE}/app.py" in problems[0] and f"`{name}`" in problems[0]
    assert "name it `cfg`" in problems[0]


@pytest.mark.parametrize(
    "line",
    [
        "cfg = load_config()",
        "cfg = request.app.state.cfg",
        "app.state.cfg = cfg",
        "def f(cfg: openCGConfig) -> None: ...",
        "entries = load_config().observability.pricing",
    ],
)
def test_python_config_named_cfg_passes(tmp_path: Path, line: str) -> None:
    py_tree(tmp_path, {f"{PIPE}/app.py": line + "\n"})
    assert pipeline_reads(tmp_path).problems == []


def test_python_unknown_config_path_is_a_problem(tmp_path: Path) -> None:
    py_tree(tmp_path, {f"{PIPE}/app.py": "def f(cfg):\n    return cfg.providers.rerank\n"})
    (problem,) = pipeline_reads(tmp_path).problems
    assert "cfg.providers.rerank" in problem and "CONFIG_METHODS" in problem
