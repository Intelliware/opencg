"""The communities step's cleanup must delete referencing rows before concepts.

relationship_edge and concept_link reference opencg.concept without ON DELETE
CASCADE, so deleting the fixture concepts first fails with a foreign-key error.
"""

from __future__ import annotations

from pathlib import Path

RUN_SH = Path(__file__).resolve().parent.parent.parent / "tests" / "smoke" / "run.sh"


def test_community_cleanup_deletes_edges_and_links_before_concepts() -> None:
    text = RUN_SH.read_text()
    start = text.index("Leave no seeded concepts behind")
    block = text[start : text.index("could not remove the community fixture concepts", start)]
    edges = block.index("DELETE FROM opencg.relationship_edge")
    links = block.index("DELETE FROM opencg.concept_link")
    concepts = block.index("DELETE FROM opencg.concept WHERE")
    assert edges < concepts and links < concepts
    # Edges in both directions.
    assert "from_concept_id IN" in block and "to_concept_id IN" in block
