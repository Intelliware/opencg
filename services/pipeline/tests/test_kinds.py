"""Kind induction, consolidation, classification and the extraction kind subset."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest
from opencg_pipeline.graph import kinds as kinds_mod
from opencg_pipeline.graph.kinds import (
    ExtractionKinds,
    KindCatalogue,
    KindEntry,
    OntologyRunner,
    build_induction_prompt,
    parse_classification,
    parse_induction,
)
from opencg_shared import metrics, openCGConfig


@dataclass
class _Reply:
    content: str
    tokens_in: int = 100
    tokens_out: int = 20
    model: str = "gemma4:31b"
    provider: str = "ollama-cloud"


class _Chat:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[tuple[str, str]] = []

    async def chat(self, *, system, user, response_schema=None):
        self.prompts.append((system, user))
        return _Reply(self.replies.pop(0) if self.replies else "{}")


@dataclass
class _Embedding:
    vector: list[float]
    tokens_in: int = 3
    model: str = "nomic-embed-text"
    provider: str = "ollama"


class _Embedder:
    """Vectors by the first word after any query prefix; unknown words get a fresh axis."""

    def __init__(self, vectors: dict[str, list[float]] | None = None) -> None:
        self.vectors = vectors or {}

    async def embed(self, text: str) -> _Embedding:
        text = text.split(": ", 1)[-1] if text.startswith("search_query") else text
        for word, vector in self.vectors.items():
            if text.lower().startswith(word.lower()):
                return _Embedding(vector)
        return _Embedding([0.0, 0.0, 1.0])


class _Tx:
    def __init__(self, store: _Store) -> None:
        self.store = store

    async def provenance(self, **kwargs: Any) -> int:
        self.store.provenance.append(kwargs)
        return len(self.store.provenance)

    async def create_kind(
        self,
        *,
        kind_id,
        name,
        definition,
        origin,
        state,
        embedding,
        provenance_id,
        parent_kind_id=None,
    ) -> str:
        self.store.created.append(
            {
                "kind_id": kind_id,
                "name": name,
                "state": state,
                "origin": origin,
                "pid": provenance_id,
            }
        )
        return kind_id

    async def add_label(self, *, kind_id, field, value, state, origin, provenance_id) -> str:
        self.store.labels.append((kind_id, field, value, state, provenance_id))
        return f"label-{len(self.store.labels)}"

    async def set_parent(self, kind_id: str, parent_kind_id: str) -> None:
        self.store.parents[kind_id] = parent_kind_id

    async def assign(self, *, concept_id, kind_id, provenance_id) -> bool:
        if concept_id in self.store.kinded:
            return False
        self.store.kinded[concept_id] = kind_id
        return True


class _TxCtx:
    def __init__(self, store: _Store) -> None:
        self.store = store

    async def __aenter__(self) -> _Tx:
        return _Tx(self.store)

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Store:
    def __init__(self, rows: list[dict[str, Any]], entries: list[KindEntry] = ()) -> None:  # type: ignore[assignment]
        self.rows = rows
        self.entries = list(entries)
        self.provenance: list[dict[str, Any]] = []
        self.created: list[dict[str, Any]] = []
        self.labels: list[tuple] = []
        self.parents: dict[str, str] = {}
        self.kinded: dict[str, str] = {}
        self.contribution_calls: list[dict[str, Any]] = []

    async def catalogue(self) -> KindCatalogue:
        entries = list(self.entries)
        for created in self.created:
            entries.append(
                KindEntry(
                    kind_id=created["kind_id"],
                    state=created["state"],
                    origin=created["origin"],
                    name=created["name"],
                    name_key=created["name"].lower(),
                )
            )
        return KindCatalogue(entries)

    async def contributions(self, *, source_prefix, since=None, unkinded_only=False):
        self.contribution_calls.append({"since": since, "unkinded_only": unkinded_only})
        rows = self.rows
        if unkinded_only:
            rows = [r for r in rows if r["concept_id"] not in self.kinded and not r.get("kind_id")]
        return rows

    def transaction(self) -> _TxCtx:
        return _TxCtx(self)


def _rows(classification: str, n: int, *, prefix: str = "c", docs: int = 5) -> list[dict[str, Any]]:
    return [
        {
            "concept_id": f"{prefix}{i}",
            "entity_id": f"{prefix}-chunk-{i % 10}",
            "name": f"{prefix.upper()} concept {i}",
            "description": None,
            "aliases": [],
            "classification": classification,
            "parent_entity_id": f"{prefix}-doc-{i % docs}",
            "title": f"{classification} doc {i % docs}",
            "concept_name": f"{prefix.upper()} concept {i}",
            "kind_id": None,
        }
        for i in range(n)
    ]


def _cfg(**ontology: Any) -> openCGConfig:
    cfg = openCGConfig()
    cfg.graph.ontology = cfg.graph.ontology.model_copy(update=ontology)
    return cfg


def _induction(*kinds: dict[str, Any]) -> str:
    return json.dumps({"kinds": list(kinds)})


def _runner(
    store: _Store, chat: _Chat, cfg: openCGConfig | None = None, embedder=None
) -> OntologyRunner:
    return OntologyRunner(store=store, cfg=cfg or _cfg(), chat=chat, embedder=embedder)


def _sample(name: str, labels: dict[str, str]) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


# --- induction -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_new_domain_yields_candidate_kinds_and_kinds_its_examples():
    store = _Store(_rows("public", 25))
    chat = _Chat(
        _induction(
            {"name": "Payment rail", "definition": "How money moves", "examples": ["C concept 1"]},
            {
                "name": "Settlement window",
                "definition": "When it settles",
                "examples": ["C concept 2"],
            },
        ),
        json.dumps({"assignments": []}),
    )
    summary = await _runner(store, chat).induce(source_prefix="git://repo/")

    assert [(k["name"], k["state"], k["origin"]) for k in store.created] == [
        ("Payment rail", "candidate", "induced"),
        ("Settlement window", "candidate", "induced"),
    ]
    assert store.kinded == {"c1": store.created[0]["kind_id"], "c2": store.created[1]["kind_id"]}
    kind_rows = [p for p in store.provenance if p["target_kind"] == "kind"]
    assert {p["activity"] for p in kind_rows} == {"kind_induction"}
    assert all(p["used_entity_ids"] for p in kind_rows)
    assert summary.kinds_created == 2 and summary.concepts_kinded == 2


@pytest.mark.asyncio
async def test_strict_mode_creates_the_kind_but_assigns_nothing():
    store = _Store(_rows("public", 25))
    chat = _Chat(
        _induction({"name": "Payment rail", "definition": "d", "examples": ["C concept 1"]}),
    )
    summary = await _runner(store, chat, _cfg(grounding="strict")).induce(source_prefix="git://r/")
    assert [k["name"] for k in store.created] == ["Payment rail"]
    assert store.kinded == {}
    assert summary.concepts_kinded == 0


@pytest.mark.asyncio
async def test_each_classification_is_induced_separately():
    store = _Store(_rows("public", 25, prefix="p") + _rows("confidential:payments", 25, prefix="s"))
    chat = _Chat(
        _induction({"name": "Public kind", "definition": "d"}),
        _induction({"name": "Secret kind", "definition": "d"}),
    )
    await _runner(store, chat, _cfg(induction_enabled=True)).induce(
        source_prefix="git://r/", classify_rest=False
    )
    induction_prompts = [user for system, user in chat.prompts if "ontology" in system]
    assert len(induction_prompts) == 2
    first, second = sorted(induction_prompts)
    assert "confidential:payments doc" in first and "public doc" not in first
    assert "public doc" in second and "confidential:payments doc" not in second


@pytest.mark.asyncio
async def test_a_group_under_the_threshold_is_skipped():
    store = _Store(_rows("public", 5))
    chat = _Chat()
    before = _sample("opencg_kind_induction_total", {"outcome": "skipped"})
    summary = await _runner(store, chat).induce(source_prefix="git://r/")
    assert chat.prompts == [] and summary.skipped == 1
    assert _sample("opencg_kind_induction_total", {"outcome": "skipped"}) == before + 1


@pytest.mark.asyncio
async def test_invalid_json_writes_nothing_and_counts_an_error():
    store = _Store(_rows("public", 25))
    before = _sample("opencg_kind_induction_total", {"outcome": "error"})
    summary = await _runner(store, _Chat("not json at all")).induce(source_prefix="git://r/")
    assert store.created == [] and store.provenance == [] and store.kinded == {}
    assert summary.errors == 1
    assert _sample("opencg_kind_induction_total", {"outcome": "error"}) == before + 1


@pytest.mark.asyncio
async def test_a_similar_kind_is_reused_with_a_candidate_alias():
    rail = KindEntry(
        kind_id="rail",
        state="confirmed",
        origin="manual",
        name="Payment rail",
        name_key="payment rail",
        embedding=[1.0, 0.0, 0.0],
    )
    store = _Store(_rows("public", 25), [rail])
    embedder = _Embedder({"Payment network": [0.99, 0.05, 0.0]})
    chat = _Chat(_induction({"name": "Payment network", "definition": "d"}))
    summary = await _runner(store, chat, embedder=embedder).induce(
        source_prefix="git://r/", classify_rest=False
    )
    assert store.created == []
    assert store.labels == [("rail", "alias", "Payment network", "candidate", 1)]
    assert summary.kinds_reused == 1


@pytest.mark.asyncio
async def test_induction_tokens_are_accounted():
    store = _Store(_rows("public", 25))
    labels = {
        "stage": "kind_induction",
        "model": "gemma4:31b",
        "provider": "ollama-cloud",
        "tenant": "default",
        "direction": "in",
    }
    before = _sample("opencg_tokens_total", labels)
    await _runner(store, _Chat(_induction({"name": "Payment rail", "definition": "d"}))).induce(
        source_prefix="git://r/", classify_rest=False
    )
    assert _sample("opencg_tokens_total", labels) == before + 100


def test_parse_induction_drops_generic_names_and_caps_the_list():
    raw = _induction(
        {"name": "Concept", "definition": "d"},
        {"name": "Thing", "definition": "d"},
        *({"name": f"Kind {i}", "definition": "d"} for i in range(30)),
    )
    parsed = parse_induction(raw, 15)
    assert parsed is not None and len(parsed) == 15
    assert all(p.name.startswith("Kind") for p in parsed)
    assert parse_induction("```json\n{oops", 15) is None


def test_the_induction_prompt_bans_generic_names_and_states_the_cap():
    system, user = build_induction_prompt([("Doc", [("Interac", None)])], [], 15)
    assert "At most 15 kinds" in system and "thing" in system
    assert "## Doc" in user and "- Interac" in user


# --- classification ------------------------------------------------------------


@pytest.mark.asyncio
async def test_classification_only_assigns_offered_kinds():
    rail = KindEntry(
        kind_id="rail",
        state="confirmed",
        origin="manual",
        name="Payment rail",
        name_key="payment rail",
    )
    store = _Store(_rows("public", 3), [rail])
    chat = _Chat(
        json.dumps(
            {"assignments": [{"index": 0, "kind": "Payment rail"}, {"index": 1, "kind": "Made up"}]}
        )
    )
    summary = await _runner(store, chat).classify(source_prefix=None, limit=None)
    assert store.kinded == {"c0": "rail"}
    assert summary.concepts_kinded == 1
    assert store.provenance[0]["activity"] == "classification"


@pytest.mark.asyncio
async def test_classification_never_offers_a_kind_from_another_classification():
    secret = KindEntry(
        kind_id="secret",
        state="confirmed",
        origin="induced",
        name="Settlement codename",
        name_key="settlement codename",
        input_classes={"confidential:legal"},
    )
    store = _Store(_rows("public", 3), [secret])
    chat = _Chat()
    await _runner(store, chat).classify(source_prefix=None, limit=None)
    assert chat.prompts == []


def test_parse_classification_ignores_bad_indices():
    raw = json.dumps(
        {
            "assignments": [
                {"index": 9, "kind": "A"},
                {"index": 0, "kind": None},
                {"index": 1, "kind": "B"},
            ]
        }
    )
    assert parse_classification(raw, 2) == {1: "B"}


# --- the extraction kind subset ------------------------------------------------


def _entries(n: int) -> list[KindEntry]:
    return [
        KindEntry(
            kind_id=f"k{i}",
            state="confirmed" if i % 2 else "candidate",
            origin="induced",
            name=f"Kind {i}",
            name_key=f"kind {i}",
            embedding=[1.0, float(i), 0.0],
        )
        for i in range(n)
    ]


def test_the_prompt_carries_a_bounded_subset_confirmed_first():
    extraction = ExtractionKinds(catalogue=KindCatalogue(_entries(120)), cfg=_cfg(), embedder=None)
    subset = extraction.subset([1.0, 0.0, 0.0], "public")
    assert len(subset) == 8
    assert all(k.state == "confirmed" for k in subset)


def test_confidential_kind_text_stays_out_of_public_prompts():
    secret = KindEntry(
        kind_id="secret",
        state="confirmed",
        origin="induced",
        name="Settlement codename",
        name_key="settlement codename",
        input_classes={"confidential:payments"},
    )
    code = KindEntry(
        kind_id="fn", state="confirmed", origin="code", name="Function", name_key="function"
    )
    extraction = ExtractionKinds(catalogue=KindCatalogue([secret, code]), cfg=_cfg(), embedder=None)
    assert extraction.subset(None, "public") == []
    assert [k.kind_id for k in extraction.subset(None, "confidential:payments")] == ["secret"]


def test_strict_mode_offers_confirmed_kinds_only():
    extraction = ExtractionKinds(
        catalogue=KindCatalogue(_entries(4)), cfg=_cfg(grounding="strict"), embedder=None
    )
    assert {k.state for k in extraction.subset(None, "public")} == {"confirmed"}


class _AssignConn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self.kinded: dict[str, str] = {}

    async def fetchval(self, sql: str, *args: Any) -> Any:
        self.calls.append((sql, args))
        if "INSERT INTO opencg.graph_provenance " in sql:
            return len(self.calls)
        if "INSERT INTO opencg.concept_kind" in sql:
            return args[0]
        if "UPDATE opencg.concept SET kind_id" in sql:
            self.kinded[args[0]] = args[1]
            return True
        return None

    async def execute(self, sql: str, *args: Any) -> None:
        self.calls.append((sql, args))


@pytest.mark.asyncio
async def test_strict_extraction_rejects_an_unconfirmed_kind():
    candidate = KindEntry(
        kind_id="k",
        state="candidate",
        origin="induced",
        name="Payment rail",
        name_key="payment rail",
    )
    extraction = ExtractionKinds(
        catalogue=KindCatalogue([candidate]), cfg=_cfg(grounding="strict"), embedder=None
    )
    conn = _AssignConn()
    before = _sample("opencg_kind_assignments_total", {"mode": "strict", "outcome": "rejected"})
    assigned = await extraction.assign(
        conn,
        tenant="default",
        concept_id="c",
        kind_name="Payment rail",
        chunk_id="ch",
        agent="a",
        activity_id="x",
    )
    assert assigned is False and conn.kinded == {}
    assert (
        _sample("opencg_kind_assignments_total", {"mode": "strict", "outcome": "rejected"})
        == before + 1
    )


@pytest.mark.asyncio
async def test_annotate_extraction_grows_a_kind_citing_the_chunk(monkeypatch):
    extraction = ExtractionKinds(catalogue=KindCatalogue(), cfg=_cfg(), embedder=None)
    conn = _AssignConn()
    assigned = await extraction.assign(
        conn,
        tenant="default",
        concept_id="interac",
        kind_name="Payment product",
        chunk_id="chunk-1",
        agent="model:x",
        activity_id="act",
    )
    assert assigned is True
    created = [args for sql, args in conn.calls if "INSERT INTO opencg.concept_kind" in sql]
    assert created and created[0][2] == "payment product" and created[0][5] == "candidate"
    snapshots = [args for sql, args in conn.calls if "graph_provenance_input" in sql]
    assert all(args[2] == ["chunk-1"] for args in snapshots)
    assert conn.kinded == {"interac": created[0][0]}
    assert extraction.catalogue.match("Payment product") is not None


@pytest.mark.asyncio
async def test_annotate_extraction_rejects_a_generic_kind():
    extraction = ExtractionKinds(catalogue=KindCatalogue(), cfg=_cfg(), embedder=None)
    conn = _AssignConn()
    assert not await extraction.assign(
        conn,
        tenant="t",
        concept_id="c",
        kind_name="Thing",
        chunk_id="ch",
        agent="a",
        activity_id="x",
    )
    assert conn.calls == []


def test_text_matching_never_resolves_to_a_code_kind():
    code = KindEntry(
        kind_id="fn", state="confirmed", origin="code", name="Function", name_key="function"
    )
    assert KindCatalogue([code]).match("Function") is None
    assert kinds_mod.is_generic("Function")


# --- Ossie kinds (add-ossie-import, D7) ------------------------------------------


def _ossie_kind() -> KindEntry:
    return KindEntry(
        kind_id="ossie-metric",
        state="confirmed",
        origin="ossie",
        name="Semantic metric",
        name_key="semantic metric",
    )


def test_ossie_kinds_stay_out_of_prompts_and_matching():
    catalogue = KindCatalogue([_ossie_kind()])
    extraction = ExtractionKinds(catalogue=catalogue, cfg=_cfg(), embedder=None)
    assert extraction.subset(None, "public") == []
    assert catalogue.match("Semantic metric") is None
    assert catalogue.nearest([1.0, 0.0]) == (None, 0.0)


def test_ossie_kind_names_are_reserved_but_not_listed_in_the_induction_prompt():
    for name in ("Semantic model", "Semantic dataset", "Semantic field", "Semantic metric"):
        assert kinds_mod.is_generic(name)
    system, _ = build_induction_prompt([("Doc", [("Interac", None)])], [], 15)
    assert "semantic" not in system.lower()


@pytest.mark.asyncio
async def test_annotate_extraction_rejects_an_ossie_kind_name():
    extraction = ExtractionKinds(
        catalogue=KindCatalogue([_ossie_kind()]), cfg=_cfg(), embedder=None
    )
    conn = _AssignConn()
    assert not await extraction.assign(
        conn,
        tenant="t",
        concept_id="c",
        kind_name="Semantic metric",
        chunk_id="ch",
        agent="a",
        activity_id="x",
    )
    assert conn.calls == []


def test_induction_and_classification_skip_the_ossie_writers_entities():
    assert "g.writer IN ('code', 'ossie')" in kinds_mod._CONTRIBUTIONS_SQL


class _FallbackConn(_AssignConn):
    """`create_kind` meets a live kind with the same name: the insert does nothing."""

    def __init__(self, existing_id: str) -> None:
        super().__init__()
        self.existing_id = existing_id

    async def fetchval(self, sql: str, *args: Any) -> Any:
        if "INSERT INTO opencg.concept_kind" in sql:
            self.calls.append((sql, args))
            return None
        if "SELECT kind_id::text FROM opencg.concept_kind" in sql:
            self.calls.append((sql, args))
            return self.existing_id
        return await super().fetchval(sql, *args)


@pytest.mark.asyncio
async def test_a_renamed_ossie_kind_is_not_reached_by_its_new_name():
    # An owner renamed "Semantic field" to "Measure"; extraction proposes "Measure".
    renamed = KindEntry(
        kind_id="ossie-field",
        state="confirmed",
        origin="ossie",
        name="Measure",
        name_key="measure",
    )
    extraction = ExtractionKinds(catalogue=KindCatalogue([renamed]), cfg=_cfg(), embedder=None)
    conn = _FallbackConn("ossie-field")
    assigned = await extraction.assign(
        conn,
        tenant="t",
        concept_id="c",
        kind_name="Measure",
        chunk_id="ch",
        agent="a",
        activity_id="x",
    )
    assert not assigned
    assert conn.kinded == {}
    # Refused before anything is written, lineage included.
    assert conn.calls == []


class _OriginConn(_FallbackConn):
    async def fetchval(self, sql: str, *args: Any) -> Any:
        if "SELECT origin FROM opencg.concept_kind" in sql:
            return "ossie"
        return await super().fetchval(sql, *args)


@pytest.mark.asyncio
async def test_the_name_fallback_never_answers_a_writer_kind_missing_from_the_catalogue():
    # The renamed Ossie kind was created after this run loaded its catalogue.
    conn = _OriginConn("ossie-field")
    outcome = await kinds_mod.consolidate(
        kinds_mod.KindTx(conn, "t"),
        KindCatalogue([]),
        name="Measure",
        definition=None,
        embedding=None,
        similarity=0.9,
        provenance_id=1,
    )
    assert outcome is None
