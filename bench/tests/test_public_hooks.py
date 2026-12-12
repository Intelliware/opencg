"""The harness hooks public sets use, and that Juniper Bay keeps its own behaviour
(add-public-benchmarks D10)."""

from __future__ import annotations

from pathlib import Path

from minicorpus import build
from opencg_bench import dataset
from opencg_bench.agent import SHARED_INSTRUCTION
from opencg_bench.arms import question_divisions
from opencg_bench.citations import fragment_doc, recall, unique_docs
from opencg_bench.preflight import ProbeResult, check_access_control, check_oidc
from opencg_bench.results import Key
from test_end_to_end import EvidenceModel, make_runner

PUB = "git://opencg-public-multihop-rag/"


class Capturing(EvidenceModel):
    def __init__(self, ds):
        super().__init__(ds)
        self.systems: list[list[str]] = []

    async def turn(self, system_blocks, messages, tools, structured):
        self.systems.append(list(system_blocks))
        return await super().turn(system_blocks, messages, tools, structured)


async def test_juniper_bay_keeps_the_shared_instruction(tmp_path: Path) -> None:
    ds = dataset.load(build(tmp_path / "c"))
    runner = make_runner(tmp_path, ds)
    client = Capturing(ds)
    runner.models["gemma"] = client
    assert runner.instruction == SHARED_INSTRUCTION
    q = next(q for q in ds.questions if q.answerable)
    await runner._conversation(Key(q.id, "-", "A0", "gemma", 1), 1)
    assert client.systems[0] == [SHARED_INSTRUCTION]


async def test_a_runner_instruction_is_every_conversations_first_block(tmp_path: Path) -> None:
    ds = dataset.load(build(tmp_path / "c"))
    runner = make_runner(tmp_path, ds)
    client = Capturing(ds)
    runner.models["gemma"] = client
    runner.instruction = "Answer the question."
    q = next(q for q in ds.questions if q.answerable)
    await runner._conversation(Key(q.id, "-", "A0", "gemma", 1), 1)
    assert client.systems[0][0] == "Answer the question."


def test_question_divisions_follow_their_own_list_when_given(tmp_path: Path) -> None:
    ds = dataset.load(build(tmp_path / "c"))
    q = next(q for q in ds.questions if q.answerable)
    routed = question_divisions(ds, q)
    assert routed == sorted({ds.docs[d].division for d in q.needed_docs if d in ds.docs})
    named = dataset.Question(
        id="n",
        kind="unanswerable",
        question="?",
        expect={},
        persona_domain="",
        a1_divisions=("sports", "business", "sports"),
    )
    assert question_divisions(ds, named) == ["business", "sports"]


def test_the_dataset_prefix_is_a_parameter() -> None:
    corpus = "git://opencg-corpus-retail-public/r-01.md#chunk=0"
    public = PUB + "mhr-0001.md#chunk=0"
    pack = "git://opencg-demo-wealth-public/mhr-0001.md"
    assert fragment_doc(corpus) == "r-01"  # the default is unchanged
    assert fragment_doc(public) == "other:mhr-0001"
    assert fragment_doc(public, PUB) == "mhr-0001"
    assert fragment_doc(pack, PUB) == "pack:mhr-0001"  # a pack never matches
    assert unique_docs([public, public, pack], PUB) == ["mhr-0001", "pack:mhr-0001"]
    calls = [
        {
            "name": "search_knowledge",
            "fragments": [{"source_uri": pack}, {"source_uri": PUB + "mhr-0002.md"}],
        }
    ]
    rec = recall(calls, "mhr-0002", ("mhr-0001",), own_prefix=PUB)
    assert rec.first_at[1] is False and rec.first_at[3] is True
    assert rec.pack_first is True and rec.support is False
    assert recall(calls, "mhr-0002", ()).conversation is False  # default prefix: corpus only


def test_check_oidc_is_the_access_checks_first_rule() -> None:
    assert check_oidc(401, 'Bearer resource_metadata="x"') == []
    assert check_oidc(200, "") and "access control is off" in check_oidc(200, "")[0]
    probe = ProbeResult(200, "", ["confidential:retail"], [])
    assert check_access_control(probe, "retail") == check_oidc(200, "")
