"""No route reads the deployment tenant (add-multi-tenancy, design D1).

A request's tenant is the caller's (`security.tenant_of`). `cfg.tenant` is for
start-up, the stub identity, vocabulary writes and `/readyz` only. This parses
the route modules and fails on a `cfg.tenant` / `app.state.cfg.tenant` read
inside a route handler (except `/readyz`) and anywhere in `graph/entitlement.py`.

`PENDING` lists handlers a later phase of the change still converts. An entry
that no longer violates fails the test, so the list can only shrink.
"""

from __future__ import annotations

import ast
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1] / "src" / "opencg_pipeline"
INGESTION = Path(__file__).resolve().parents[2] / "ingestion" / "src" / "opencg_ingestion"

ROUTE_MODULES = [
    PIPELINE / "admin_routes.py",
    PIPELINE / "graph" / "routes.py",
    PIPELINE / "app.py",
    INGESTION / "server.py",
]
WHOLE_MODULES = [PIPELINE / "graph" / "entitlement.py"]
HTTP_VERBS = {"get", "post", "put", "patch", "delete"}
EXEMPT_PATHS = {"/readyz"}

# (module file name, function) pairs not yet converted; phases 2, 3 and 6 empty it.
PENDING: set[tuple[str, str]] = {
    # phase 2: catalogue and Qdrant
    ("admin_routes.py", "edit_entity_description"),
    ("admin_routes.py", "get_entity"),
    ("admin_routes.py", "list_entities"),
    ("admin_routes.py", "list_entity_sources"),
    ("admin_routes.py", "rate_understanding"),
    ("admin_routes.py", "tombstone_entity"),
    ("admin_routes.py", "vector_search"),
    # phase 3: graph
    ("entitlement.py", "entitle_graph"),
    ("routes.py", "create_vocabulary"),
    ("routes.py", "deprecate_vocabulary"),
    ("routes.py", "get_concept"),
    ("routes.py", "list_concepts"),
    ("routes.py", "list_edges"),
    ("routes.py", "merge_concepts"),
    ("routes.py", "patch_concept"),
    ("routes.py", "patch_edge"),
    ("routes.py", "patch_vocabulary"),
    # phase 6: ingestion
    ("server.py", "connectors"),
}


def _is_route(fn: ast.AST) -> tuple[bool, str | None]:
    if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
        return False, None
    for dec in fn.decorator_list:
        if (
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr in HTTP_VERBS
        ):
            first = dec.args[0] if dec.args else None
            path = first.value if isinstance(first, ast.Constant) else None
            return True, path
    return False, None


def _reads_cfg_tenant(node: ast.AST) -> list[int]:
    lines = []
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Attribute)
            and sub.attr == "tenant"
            and isinstance(sub.ctx, ast.Load)
        ):
            base = sub.value
            name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", None)
            if name == "cfg":
                lines.append(sub.lineno)
    return lines


def _violations() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path in ROUTE_MODULES:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            is_route, route_path = _is_route(node)
            if is_route and route_path not in EXEMPT_PATHS and _reads_cfg_tenant(node):
                found.add((path.name, node.name))
    for path in WHOLE_MODULES:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and _reads_cfg_tenant(node):
                found.add((path.name, node.name))
    return found


def test_the_walker_sees_route_handlers():
    tree = ast.parse((PIPELINE / "admin_routes.py").read_text())
    assert any(_is_route(n)[0] for n in ast.walk(tree))


def test_the_walker_flags_a_cfg_tenant_read():
    tree = ast.parse(
        "@router.get('/x')\nasync def h(request):\n    return request.app.state.cfg.tenant\n"
    )
    fn = tree.body[0]
    assert _is_route(fn) == (True, "/x")
    assert _reads_cfg_tenant(fn)
    ok = ast.parse("@router.get('/x')\nasync def h(request):\n    return tenant_of(request)\n")
    assert not _reads_cfg_tenant(ok.body[0])


def test_no_new_configured_tenant_reads_in_routes():
    new = _violations() - PENDING
    assert new == set(), f"route handlers reading the deployment tenant: {sorted(new)}"


def test_pending_list_has_no_stale_entries():
    stale = PENDING - _violations()
    assert stale == set(), f"already converted, remove from PENDING: {sorted(stale)}"
