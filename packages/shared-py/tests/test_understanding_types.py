"""Wire types for document understandings and ratings (add-document-understanding)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from opencg_shared import (
    Entity,
    EntityListItem,
    UnderstandingMeta,
    UnderstandingRatingRequest,
    UnderstandingRatingResponse,
)
from pydantic import ValidationError

NOW = datetime(2026, 12, 11, tzinfo=UTC)
ITEM = {
    "entity_id": "e1",
    "tenant": "default",
    "source": "git",
    "source_uri": "git://x/policy.md",
    "classification": "internal",
    "freshness_state": "fresh",
    "updated_at": NOW,
}


def test_list_item_quality_fields_are_optional():
    item = EntityListItem.model_validate(ITEM)
    assert item.quality_score is None
    assert item.quality_rating_count == 0


def test_list_item_accepts_a_numeric_score():
    item = EntityListItem.model_validate(
        {**ITEM, "quality_score": Decimal("4.20"), "quality_rating_count": 5}
    )
    assert item.quality_score == 4.2


def test_meta_leaves_tokens_and_hashes_off_the_wire():
    meta = UnderstandingMeta.model_validate(
        {
            "model": "gemma4:31b",
            "prompt_version": "understanding-v1",
            "generated_at": NOW.isoformat(),
            "content_hash": "abc",
            "understanding_hash": "def",
            "tokens_in": 1800,
            "tokens_out": 140,
            "input_truncated": True,
            "clipped": False,
        }
    )
    dumped = meta.model_dump()
    assert dumped["input_truncated"] is True
    for hidden in ("content_hash", "understanding_hash", "tokens_in", "tokens_out"):
        assert hidden not in dumped


def test_entity_understanding_fields_default_to_none():
    entity = Entity.model_validate(
        {
            **ITEM,
            "body": "b",
            "content_hash": "h",
            "created_at": NOW,
            "ingested_at": NOW,
            "last_verified_at": NOW,
        }
    )
    assert entity.understanding is None
    assert entity.understanding_meta is None
    assert entity.my_rating is None


@pytest.mark.parametrize(
    "body",
    [{"score": 0}, {"score": 6}, {"score": 3, "stars": 3}, {"score": 3, "comment": "x" * 501}],
)
def test_rating_request_rejects_bad_bodies(body):
    with pytest.raises(ValidationError):
        UnderstandingRatingRequest.model_validate(body)


def test_rating_response_round_trips():
    resp = UnderstandingRatingResponse.model_validate(
        {
            "quality_score": Decimal("4.50"),
            "quality_rating_count": 2,
            "my_rating": {"score": 4, "comment": None, "created_at": NOW},
        }
    )
    assert resp.quality_score == 4.5
    assert resp.my_rating is not None and resp.my_rating.score == 4
