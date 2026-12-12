"""Wire types (add-supersession-aware-retrieval, design D6)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opencg_shared import ContextFragment, FragmentVersion, RetrievalRequest
from pydantic import ValidationError


def test_fragment_version_key_only_when_set():
    plain = ContextFragment(
        entity_id="e", source="git", source_uri="u", text="t", score=1, tokens=1
    )
    versioned = plain.model_copy(update={"version": FragmentVersion(status="current")})
    assert "version" not in plain.model_dump()
    assert "title" in plain.model_dump()  # other nulls stay
    assert versioned.model_dump()["version"]["status"] == "current"

    app = FastAPI()

    @app.get("/f", response_model=list[ContextFragment])
    def fragments():
        return [plain, versioned]

    first, second = TestClient(app).get("/f").json()
    assert "version" not in first
    assert second["version"] == {
        "document_id": None,
        "version": None,
        "effective": None,
        "status": "current",
        "supersedes": [],
        "superseded_by": [],
    }


def test_include_superseded_is_a_strict_boolean():
    base = {
        "correlation_id": "c",
        "identity": {"principal": "p", "roles": ["reader"], "tenant": "t"},
        "tool": "retrieve_for_context",
        "query": "q",
    }
    assert RetrievalRequest(**base).include_superseded is False
    assert RetrievalRequest(**base, include_superseded=True).include_superseded is True
    for value in ("true", "yes", 1):
        with pytest.raises(ValidationError):
            RetrievalRequest(**base, include_superseded=value)
