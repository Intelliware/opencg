"""Shared helpers for scripts/check-dashboards.py and scripts/check-alerts.py."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE_OBSERVABILITY = ROOT / "infra" / "compose" / "docker-compose.observability.yml"
OPERATIONS_DOC = ROOT / "docs" / "OPERATIONS.md"

# Families the MCP server (TypeScript, prom-client) exposes. They share their
# names with families in opencg_shared.metrics, but list them explicitly so the
# lint still accepts them if the Python module ever drops one.
MCP_SERVER_FAMILIES = {
    "opencg_requests_total": "counter",
    "opencg_stage_latency_seconds": "histogram",
}

SAMPLE_SUFFIXES = {
    "counter": ("_total", "_created"),
    "histogram": ("_bucket", "_count", "_sum", "_created"),
    "summary": ("_count", "_sum", "_created"),
    "gauge": ("",),
    "info": ("_info",),
    "stateset": ("",),
    "enum": ("",),
    "unknown": ("",),
}

METRIC_NAME_RE = re.compile(r"\bopencg_[A-Za-z0-9_]+")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(```+|~~~+)")
_MD_LINK_RE = re.compile(r"(!?)\[([^\]]*)\]\(\s*<?([^)\s>]*)>?(?:\s+\"[^\"]*\")?\s*\)")


def _family_base(family: str, mtype: str) -> str:
    if mtype == "counter" and family.endswith("_total"):
        return family[: -len("_total")]
    return family


def _sample_names(family: str, mtype: str) -> set[str]:
    """The sample names Prometheus exposes for a family of `mtype`."""
    base = _family_base(family, mtype)
    return {base + suffix for suffix in SAMPLE_SUFFIXES.get(mtype, ("",))}


def known_metric_names() -> set[str]:
    """Every sample name defined by opencg_shared.metrics plus the MCP server."""
    import opencg_shared.metrics as metrics_module
    from prometheus_client import CollectorRegistry
    from prometheus_client.metrics import MetricWrapperBase

    names: set[str] = set()
    # Counter and histogram families have no sample under their bare name, so
    # a query on one would always be empty; reject it.
    bare: set[str] = set()

    def add(family: str, mtype: str) -> None:
        names.update(_sample_names(family, mtype))
        if mtype in ("counter", "histogram", "summary"):
            bare.add(_family_base(family, mtype))

    registries: list[CollectorRegistry] = []
    for value in vars(metrics_module).values():
        if isinstance(value, MetricWrapperBase):
            add(value._name, getattr(value, "_type", "unknown"))
        elif isinstance(value, CollectorRegistry):
            registries.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                if isinstance(item, MetricWrapperBase):
                    add(item._name, getattr(item, "_type", "unknown"))
    for registry in registries:
        names.update(getattr(registry, "_names_to_collectors", {}))
    for family, mtype in MCP_SERVER_FAMILIES.items():
        add(family, mtype)
    return {n for n in names - bare if n.startswith("opencg_")}


def compose_image(image_repo: str, compose_path: Path = COMPOSE_OBSERVABILITY) -> str | None:
    """Return the pinned `<image_repo>:<tag>` from the observability compose file."""
    if not compose_path.exists():
        return None
    pattern = re.compile(rf"image:\s*({re.escape(image_repo)}:\S+)")
    match = pattern.search(compose_path.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def _strip_inline(text: str) -> str:
    text = _MD_LINK_RE.sub(lambda m: m.group(2), text)
    parts = re.split(r"(`+[^`]*`+)", text)
    return "".join(
        p.strip("`") if p.startswith("`") else re.sub(r"(\*\*|__|\*)", "", p) for p in parts
    )


def _slug(text: str) -> str:
    text = _strip_inline(text).strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def markdown_anchors(path: Path) -> set[str]:
    """Return GitHub-style heading anchors from a Markdown file, ignoring code blocks."""
    seen: dict[str, int] = {}
    out: set[str] = set()
    in_fence = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        if _FENCE_RE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _HEADING_RE.match(raw)
        if not match:
            continue
        base = _slug(match.group(2))
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.add(base if n == 0 else f"{base}-{n}")
    return out
