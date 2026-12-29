"""Unit tests for scripts/check-service-env.py (run by `make test-scripts`).

The read-set tests run against small synthetic source trees; the rule tests run
the whole check against a throwaway copy of the files it reads (the compose
files, the two env templates, the services' sources and the host-side readers).
Nothing here starts Docker or reads a real `.env`.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
import yaml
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
                "OPENCG__PROVIDERS__CHAT__ADAPTER",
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
        ("providers.speech", "providers.speech"),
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


def test_python_comments_are_not_reads(tmp_path: Path) -> None:
    py_tree(
        tmp_path,
        {
            f"{PIPE}/app.py": '# was os.environ.get("OPENCG__OLD__NAME")\n'
            "X = 1  # settings = load_config(); cfg.providers.speech\n"
            'Y = "# not a comment: OPENCG__IN__STRING"\n',
        },
    )
    reads = pipeline_reads(tmp_path)
    assert reads.problems == []
    assert reads.names == set()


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
    py_tree(tmp_path, {f"{PIPE}/app.py": "def f(cfg):\n    return cfg.providers.speech\n"})
    (problem,) = pipeline_reads(tmp_path).problems
    assert "cfg.providers.speech" in problem and "CONFIG_METHODS" in problem


def test_python_endpoint_for_reads_only_its_capability(tmp_path: Path) -> None:
    py_tree(tmp_path, {f"{PIPE}/app.py": "def f(cfg):\n    return cfg.endpoint_for('rerank')\n"})
    reads = pipeline_reads(tmp_path)
    assert reads.problems == []
    assert reads.names == {
        "OPENCG__PROVIDERS__RERANK__PROVIDER",
        "OPENCG__PROVIDERS__RERANK__BASE_URL",
        "OPENCG__PROVIDERS__RERANK__MODEL",
        "OPENCG__PROVIDERS__RERANK__API_KEY",
        "OPENCG__PROVIDERS__RERANK__ADAPTER",
    }


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ("cfg.endpoint_for(capability)", "without a literal capability"),
        ("cfg.endpoint_for('speech')", "providers.speech"),
    ],
)
def test_python_endpoint_for_problems(tmp_path: Path, call: str, expected: str) -> None:
    py_tree(tmp_path, {f"{PIPE}/app.py": f"def f(cfg, capability):\n    return {call}\n"})
    (problem,) = pipeline_reads(tmp_path).problems
    assert expected in problem


# --- the whole check, on a copy of the repository --------------------------------------------

COPIED = (
    "infra/compose",
    ".env.example",
    ".env.keycloak.example",
    "packages/shared-py/src",
    "services/pipeline/src",
    "services/ingestion/src",
    "services/projector/src",
    "services/mcp-server/src",
    "services/admin-ui/src",
    "bench/src",
    "tests/smoke/run.sh",
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for rel in COPIED:
        src, dst = REPO / rel, tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
        else:
            shutil.copy(src, dst)
    return tmp_path


def edit_compose(root: Path, name: str, change) -> None:
    path = root / "infra" / "compose" / name
    data = yaml.safe_load(path.read_text())
    change(data["services"])
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def append(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.write_text(path.read_text() + text)


def test_repository_passes() -> None:
    assert cse.check(REPO) == []


def test_copy_passes(root: Path) -> None:
    assert cse.check(root) == []


def test_main_exit_codes(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cse.main(["check", str(root)]) == 0
    assert "✓" in capsys.readouterr().out
    append(root, ".env.example", "OPENCG__UNUSED__SETTING=x\n")
    assert cse.main(["check", str(root)]) == 1
    assert "OPENCG__UNUSED__SETTING" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("file", "service"),
    [("docker-compose.smoke.yml", "ingestion"), ("docker-compose.yml", "qdrant")],
)
def test_env_file_refused(root: Path, file: str, service: str) -> None:
    edit_compose(root, file, lambda s: s[service].update(env_file="../../.env"))
    assert cse.check(root) == [
        f"infra/compose/{file}: service `{service}` has env_file; list the settings it reads "
        "under environment: instead"
    ]


def test_setting_given_to_a_service_that_does_not_read_it(root: Path) -> None:
    edit_compose(
        root,
        "docker-compose.yml",
        lambda s: s["mcp-server"]["environment"].update(OPENCG__PROVIDERS__CHAT__API_KEY=None),
    )
    assert cse.check(root) == [
        "infra/compose/docker-compose.yml: `mcp-server` is given OPENCG__PROVIDERS__CHAT__API_KEY, "
        "which its code doesn't read; remove it from the service's environment:"
    ]


def test_catalogue_entry_settings_count_as_reads_of_the_catalogue(root: Path) -> None:
    env = {
        "OPENCG__PROVIDERS__CHAT_MODELS__ALT__MODEL": "m",
        "OPENCG__PROVIDERS__CHAT_MODELS__ALT__API_KEY": "",
    }
    edit_compose(
        root,
        "docker-compose.smoke.yml",
        lambda s: s["pipeline"].setdefault("environment", {}).update(env),
    )
    assert cse.check(root) == []


def test_catalogue_entry_setting_needs_a_real_entry_field(root: Path) -> None:
    edit_compose(
        root,
        "docker-compose.smoke.yml",
        lambda s: s["pipeline"]
        .setdefault("environment", {})
        .update(OPENCG__PROVIDERS__CHAT_MODELS__ALT__BOGUS="x"),
    )
    assert len(cse.check(root)) == 1


def test_overlay_key_must_be_read_too(root: Path) -> None:
    edit_compose(
        root,
        "docker-compose.oidc.yml",
        # The overlay's services share one anchor; give admin-ui its own copy.
        lambda s: s["admin-ui"].update(
            environment={**s["admin-ui"]["environment"], "OPENCG__OPA__URL": "http://opa:8181"}
        ),
    )
    assert cse.check(root) == [
        "infra/compose/docker-compose.oidc.yml: `admin-ui` is given OPENCG__OPA__URL, which its "
        "code doesn't read; remove it from the service's environment:"
    ]


@pytest.mark.parametrize(
    ("service", "key"),
    [
        ("admin-ui", "OPENCG__PIPELINE__URL"),
        ("ingestion", "OPENCG__PROVIDERS__CHAT__MODEL"),  # one leaf of `cfg.providers.chat`
        ("ingestion", "OPENCG__INGESTION__GIT__LOCAL_ROOTS"),  # an overlay doesn't count
        ("ingestion", "PROMETHEUS_MULTIPROC_DIR"),  # required wiring
        ("pipeline", "OPENCG__MCP__OAUTH_PASSWORD"),  # a removed stopgap it refuses
    ],
)
def test_setting_read_but_not_given(root: Path, service: str, key: str) -> None:
    def drop(services: dict) -> None:
        env = services[service]["environment"]
        assert key in env
        del env[key]

    edit_compose(root, "docker-compose.yml", drop)
    assert cse.check(root) == [
        f"infra/compose/docker-compose.yml: `{service}` reads {key} but isn't given it; "
        f"add `{key}:` to the service's environment:"
    ]


def test_keycloak_secret_refused(root: Path) -> None:
    edit_compose(
        root,
        "docker-compose.yml",
        lambda s: s["ingestion"]["environment"].update(OPENCG__KEYCLOAK__ADMIN_PASSWORD=None),
    )
    assert cse.check(root) == [
        "infra/compose/docker-compose.yml: `ingestion` is given OPENCG__KEYCLOAK__ADMIN_PASSWORD, "
        "a bundled Keycloak secret from .env.keycloak.example; no openCG service may receive it"
    ]


def test_missing_service_is_reported(root: Path) -> None:
    edit_compose(root, "docker-compose.yml", lambda s: s.pop("mcp-server"))
    assert "infra/compose/docker-compose.yml: no service `mcp-server`" in cse.check(root)


def test_new_node_read_needs_the_setting(root: Path) -> None:
    write(
        root,
        "services/admin-ui/src/lib/new.ts",
        "export const x = process.env.OPENCG__ADMIN_UI__NEW_SETTING;\n",
    )
    assert cse.check(root) == [
        "infra/compose/docker-compose.yml: `admin-ui` reads OPENCG__ADMIN_UI__NEW_SETTING but isn't "
        "given it; add `OPENCG__ADMIN_UI__NEW_SETTING:` to the service's environment:"
    ]


def test_new_python_read_in_shared_code_needs_it_in_both(root: Path) -> None:
    append(root, f"{SHARED}/authz.py", '\nNEW = os.environ.get("OPENCG__OPA__NEW")\n')
    problems = cse.check(root)
    assert len(problems) == 2
    assert all("reads OPENCG__OPA__NEW" in p for p in problems)
    assert {p.split("`")[1] for p in problems} == {"pipeline", "ingestion"}


def test_python_name_rule_in_a_service_module(root: Path) -> None:
    append(root, f"{PIPE}/app.py", "\nsettings = load_config()\n")
    (problem,) = cse.check(root)
    assert problem.startswith(f"{PIPE}/app.py: holds the configuration in `settings`")


def test_dead_template_line(root: Path) -> None:
    append(root, ".env.example", "# OPENCG__UNUSED__SETTING=x\n")
    assert cse.check(root) == [
        ".env.example: OPENCG__UNUSED__SETTING reaches no service, compose substitution or "
        "host-side reader; remove the line, or give it to the service that reads it"
    ]


def test_commented_out_substitution_does_not_count(root: Path) -> None:
    append(root, ".env.example", "# OPENCG__UNUSED__SETTING=x\n")
    append(root, "infra/compose/docker-compose.yml", "# x: ${OPENCG__UNUSED__SETTING}\n")
    assert [p.split(":")[1].split()[0] for p in cse.check(root)] == ["OPENCG__UNUSED__SETTING"]


def test_substituted_template_line_passes(root: Path) -> None:
    # OPENCG__POSTGRES__USER reaches no container by name, only through ${...}.
    assert "OPENCG__POSTGRES__USER" in cse.assigned_names(root / ".env.example", commented=True)
    assert cse.check(root) == []


def test_host_side_reader_must_mention_the_name(root: Path) -> None:
    path = root / "tests/smoke/run.sh"
    path.write_text(path.read_text().replace("SMOKE_CHAT_MODE", "SMOKE_MODE"))
    assert [p.split(":")[1].split()[0] for p in cse.check(root)] == ["SMOKE_CHAT_MODE"]


def test_never_opens_the_operator_env_files(root: Path) -> None:
    for name in (".env", ".env.keycloak"):
        path = root / name
        path.write_text("OPENCG__UNUSED__SETTING=x\n")
        path.chmod(0)
    try:
        assert cse.check(root) == []
    finally:
        for name in (".env", ".env.keycloak"):
            (root / name).chmod(0o600)


def test_duplicate_keys_are_found(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "c.yml",
        "x-a: &a\n  A_ONE: x\n"
        "services:\n"
        "  one:\n    environment:\n      <<: *a\n      OWN_KEY:\n      OTHER:\n      OWN_KEY:\n",
    )
    assert cse.duplicate_keys(path) == [("OWN_KEY", 9)]


def test_hot_reload_overlay_may_set_only_the_watcher_variables(root: Path) -> None:
    assert cse.check(root) == []
    path = root / "infra" / "compose" / "docker-compose.hot-reload.yml"
    path.write_text(
        path.read_text().replace(
            'WATCHPACK_POLLING: "true"', 'WATCHPACK_POLLING: "true"\n      OPENCG__OPA__URL: x'
        )
    )
    assert cse.check(root) == [
        "infra/compose/docker-compose.hot-reload.yml: `admin-ui` is given OPENCG__OPA__URL, which "
        "its code doesn't read; remove it from the service's environment:"
    ]


def test_local_prod_overlay_is_read_with_its_reset_tags(root: Path) -> None:
    assert (root / "infra" / "compose" / "docker-compose.local-prod.yml").is_file()
    assert cse.check(root) == []
