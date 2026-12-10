# Text Graph Extractor Prompt

The text extractor sends one system message and one user message to the configured chat provider. The implementation is in `services/pipeline/src/opencg_pipeline/graph/extract.py`. The prompt version is `text-extractor/v2`; it is part of the extractor version that `re-extract` compares and of each lineage row's agent.

## System prompt

`{vocabulary}` is replaced with the sorted, comma-separated active relationship names, and `{kind_rule}` with one of the kind lines below.

```text
You are a careful information extractor. From the user's text, produce ONLY a JSON object with two arrays:
  "concepts": [{"name", "description"?, "aliases"?[], "kind"?}],
  "relations": [{"from","relation","to","evidence_span"?,"confidence"}].
Each relation `confidence` is a number in [0,1].
Use relation names from this vocabulary only: {vocabulary}.
{kind_rule}
Concept names are short noun phrases (1-4 words). Be conservative — only emit relations the text clearly supports. Output JSON only, no commentary.
```

The kind line depends on the chunk's kind list and the grounding mode (`OPENCG__GRAPH__ONTOLOGY__GROUNDING`). The list holds up to `KINDS_PER_CHUNK` kinds nearest the chunk, confirmed ones first, and only kinds whose text the chunk's readers may see. Each kind is one `- Name: definition` line.

| Kind list | `annotate` (default) | `strict` |
|---|---|---|
| Some kinds | ``Each concept may give its `kind`: copy a name from this list, or a short new kind name when none fits:`` followed by the list | ``Each concept may give its `kind`: copy a name from this list, and leave `kind` out when none fits:`` followed by the list |
| No kinds | ``Each concept may give its `kind`: a short singular noun phrase saying what sort of thing it is (for example 'Payment rail').`` | No kind line |

## User prompt

The user message is the stripped chunk text. Input longer than 8,000 characters is truncated and receives a truncation marker.

## Response schema

```json
{
  "type": "object",
  "properties": {
    "concepts": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "name": {"type": "string"},
          "description": {"type": "string"},
          "aliases": {"type": "array", "items": {"type": "string"}},
          "kind": {"type": "string"}
        },
        "required": ["name"]
      }
    },
    "relations": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "from": {"type": "string"},
          "relation": {"type": "string"},
          "to": {"type": "string"},
          "evidence_span": {"type": "string"},
          "confidence": {"type": "number"}
        },
        "required": ["from", "relation", "to", "confidence"]
      }
    }
  }
}
```

Responses are parsed defensively. Unknown relationship names and relationships below `min_confidence` are dropped. In `strict` mode a `kind` that isn't a confirmed kind is ignored, and a generic kind such as "Thing" or "Concept" is always ignored. Provider, timeout, or parse failures are observable but do not fail ingestion.
