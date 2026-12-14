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

## Relationship inference prompt

The enrichment worker's relationship inference (when `enrichment.inference.enabled` is true) runs a second, smaller prompt over one document at a time. It sees only concepts the extractor already found in different sections, so it can connect them but never invents one. The system prompt asks for JSON of the form `{"relations": [{"from", "relation", "to", "evidence_span"?, "confidence"}]}`, with `from` and `to` copied exactly from the list and `relation` taken from the same vocabulary as above. The user message lists the document title and up to `enrichment.inference.max_concepts` concepts, each with its description and a snippet of up to 300 characters around its first mention.

The reply is filtered like the extractor's: unknown concepts, unknown relation names, self-loops, relations between concepts that share every chunk, and anything below `providers.extraction.min_confidence` are dropped. A reply that isn't JSON counts as a failed document. New edges are `candidate` edges with `extractor_version` `relationship-inference/v1/<model>`.
