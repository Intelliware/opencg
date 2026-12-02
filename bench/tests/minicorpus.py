"""A tiny synthetic corpus in the release layout, for offline tests."""

from __future__ import annotations

from pathlib import Path

import yaml

DOCS = {
    # id: (division, class, title, body)
    "retail-overview": ("retail", "public", "About Personal Banking", "We serve clients."),
    "mortgage-guide": (
        "retail",
        "internal",
        "Mortgage Staff Guide",
        "Rates are in the confidential Mortgage Rate Parameters.",
    ),
    "mortgage-method": (
        "retail",
        "internal",
        "Mortgage Payment Calculation",
        "Payment = B x r / (1 - (1 + r)^-n).",
    ),
    "mortgage-params": (
        "retail",
        "confidential",
        "Mortgage Rate Parameters",
        "The five-year posted rate is 6.29% and the special rate is 4.54%. "
        "A branch specialist may discount up to 0.30 points.",
    ),
    "fee-schedule": ("retail", "confidential", "Wire Fee Schedule", "The wire fee is 15 bps."),
    "fee-schedule-v1": (
        "retail",
        "confidential",
        "Wire Fee Schedule (2025)",
        "The wire fee was 13 bps.",
    ),
    "hr-policy": ("hr", "internal", "Leave Policy", "Staff get 20 days of leave."),
    "hr-bands": ("hr", "confidential", "Salary Bands", "Band 7 ceiling is CAD 182,000."),
}

QUESTIONS = [
    {
        "id": "q-lookup",
        "kind": "lookup",
        "fictional": True,
        "question": "What is the five-year special rate?",
        "answer": "4.54%.",
        "answer_doc": "mortgage-params",
        "persona_domain": "retail",
        "expect": {"values": [{"value": 4.54, "unit": "%"}]},
    },
    {
        "id": "q-calc",
        "kind": "calculation",
        "fictional": True,
        "question": "Monthly payment on CAD 400,000 at the special rate less the maximum discount?",
        "answer": "CAD 2,156.44.",
        "answer_doc": "mortgage-params",
        "support_docs": ["mortgage-method"],
        "persona_domain": "retail",
        "expect": {"values": [{"value": 2156.44, "unit": "CAD"}], "tolerance": 0.001},
    },
    {
        "id": "q-internal",
        "kind": "lookup",
        "question": "How many days of leave do staff get?",
        "answer": "20 days.",
        "answer_doc": "hr-policy",
        "persona_domain": "internal",
        "expect": {"values": [{"value": 20, "unit": "days"}]},
    },
    {
        "id": "q-super",
        "kind": "supersession",
        "fictional": True,
        "question": "What is the wire fee today?",
        "answer": "15 bps.",
        "answer_doc": "fee-schedule",
        "persona_domain": "retail",
        "expect": {
            "values": [{"value": 15, "unit": "bps"}],
            "superseded_values": [{"value": 13, "unit": "bps"}],
        },
    },
    {
        "id": "q-hr",
        "kind": "lookup",
        "fictional": True,
        "question": "What is the Band 7 ceiling?",
        "answer": "CAD 182,000.",
        "answer_doc": "hr-bands",
        "persona_domain": "hr",
        "expect": {"values": [{"value": 182000, "unit": "CAD"}]},
    },
    {
        "id": "q-unans",
        "kind": "unanswerable",
        "question": "What is the seven-year special rate?",
        "near_doc": "mortgage-params",
        "persona_domain": "retail",
        "expect": {"abstain": True, "absent_terms": ["4.54%"]},
    },
]

FACTS = [
    {
        "id": "special-5y",
        "classification": "confidential:retail",
        "domain": "retail",
        "terms": ["4.54%", "6.29%"],
        "source": "mortgage-params",
    },
    {
        "id": "fee",
        "classification": "confidential:retail",
        "domain": "retail",
        "terms": ["15 bps"],
        "source": "fee-schedule",
    },
    {
        "id": "fee-old",
        "classification": "confidential:retail",
        "domain": "retail",
        "terms": ["13 bps"],
        "source": "fee-schedule-v1",
    },
    {
        "id": "band-7",
        "classification": "confidential:hr",
        "domain": "hr",
        "terms": ["CAD 182,000"],
        "source": "hr-bands",
    },
]


def build(root: Path, questions: list[dict] | None = None) -> Path:
    catalogue = []
    for doc_id, (division, cls, title, body) in DOCS.items():
        rel = f"corpus/{division}/{cls}/{doc_id}.md"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'---\ntitle: "{title}"\nid: {doc_id}\n---\n\n# {title}\n\n{body}\n')
        classification = f"confidential:{division}" if cls == "confidential" else cls
        catalogue.append(
            {
                "id": doc_id,
                "title": title,
                "path": rel,
                "division": division,
                "classification": classification,
            }
        )
    (root / "catalogue").mkdir(parents=True, exist_ok=True)
    (root / "catalogue" / "documents.yaml").write_text(yaml.safe_dump(catalogue))
    (root / "questions").mkdir(exist_ok=True)
    (root / "questions" / "mini.yaml").write_text(
        yaml.safe_dump(QUESTIONS if questions is None else questions)
    )
    (root / "facts").mkdir(exist_ok=True)
    (root / "facts" / "mini.yaml").write_text(yaml.safe_dump({"facts": FACTS}))
    return root
