## Context

The retrieval path (`services/pipeline/src/opencg_pipeline/app.py`, `/retrieve`) runs identity, hybrid retrieval, entitle and assemble:

- **Hybrid retrieval** (`stages/hybrid_retrieval.py`) runs two legs in parallel and fuses them with reciprocal rank fusion (RRF), then cuts to `top_k`:
  - **dense:** the query embedding against Qdrant, overfetched 2× to survive tombstone filtering, then cut to `top_k`;
  - **lexical:** `CatalogStore.lexical_search`, Postgres `to_tsvector('simple', title || body)` plus trigram similarity over **every** live entity row, `LIMIT top_k`.
- **Entitle** (`stages/entitle.py`) sends the `top_k` candidates to OPA in one call and drops the denied ones. Nothing backfills them.
- **Assemble** packs the allowed candidates greedily into the token budget.

Ingestion (`services/ingestion/.../pipeline_runner.py`):
- writes a **parent** row per file (the whole body, `parent_entity_id` NULL) and a **chunk** row per chunk (`parent_entity_id` set, title `<path> (chunk n)`);
- embeds the raw chunk text only, with no prefix;
- uses the git connector's title, which is the file's relative path.

The parent row is never embedded, so the dense leg only ever returns chunks; the lexical leg returns parents too.

The MCP server returns `JSON.stringify(result, null, 2)` as the tool's text content (`server.ts`), so the model reads `usage.by_stage`, `by_provider` and the cost fields on every call. `filters` is in the request schema at every layer, but `/retrieve` never reads it.

On the Juniper Bay corpus v1.0.0, `make demo-corpus-smoke` finds the answering document in the top 10 for 319/345 questions (92.5%) as the question's own persona. The benchmark baseline (`add-benchmark-harness`) is this change's reference row.

## Goals / Non-Goals

**Goals:**
- Fix each of the item's seven defects, each behind its own switch, so each can be measured alone.
- Give a restricted identity `top_k` allowed fragments wherever that many allowed matches exist.
- Keep every fix within the harness's keep rule: no leaks, and no regression beyond the margins on any gated metric.

**Non-Goals:**
- Reranking, compression or a cross-encoder (`add-rerank-and-compression`).
- Front matter as metadata or links (`add-document-links`). Only `title` is read here.
- Changing chunk sizes or the chunking algorithm, beyond recording heading paths.
- A new embedding model. The profile mechanism allows one, but this change keeps `nomic-embed-text`.
- Supersession, answerability, or the graph in retrieval.

## Decisions

### D1. Keyword search over chunk rows only

`lexical_search` adds `AND parent_entity_id IS NOT NULL`.

*Why:* the dense leg can only return chunks, because only chunks are embedded. Letting the lexical leg return the parent puts the same text into the fused list twice: once as the file and once as its chunk. The file is the longer of the two, so it usually loses the token budget anyway. It is also the more likely to fall to `budget_exhausted` and push a useful chunk out.

*Alternative:* collapse parents and chunks into one result per document. That is a grouping change, and it belongs with reranking.

*Risk:* a future connector that writes unchunked, standalone rows would vanish from keyword search. → The spec states the behaviour ("a whole-document row whose chunks are indexed is not returned"), not the SQL. Today git is the only connector and every non-empty git document is chunked, so `parent_entity_id IS NOT NULL` implements it exactly. A connector that writes standalone rows switches the query to `NOT EXISTS (a live child)`.

### D2. English text search through a stored, weighted column

`080_retrieval_fts.sql` adds:

```sql
ALTER TABLE opencg.entity ADD COLUMN IF NOT EXISTS search_tsv tsvector
  GENERATED ALWAYS AS (
    setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
    setweight(to_tsvector('english', body), 'B')
  ) STORED;
CREATE INDEX IF NOT EXISTS entity_search_tsv_ix ON opencg.entity USING gin (search_tsv);
```

The query matches **any** of the question's terms:
- **Building the query:** the pipeline takes `to_tsvector('english', $2)`'s lexemes, quotes each one, joins them with `|` and casts the text to `tsquery`. The cast takes each lexeme as it is. `to_tsquery` would parse a quoted lexeme again and split a URL or path lexeme such as `example.com/a/b?key=foo` into a phrase that no longer matches the stored one.
- **Ranking:** first by the number of distinct query lexemes the row contains (`length(search_tsv) - length(ts_delete(search_tsv, lexemes))`), then by `ts_rank_cd(search_tsv, q)`. With an OR query, `ts_rank_cd` counts every occurrence: "fee fee" scored 0.8 against 0.4 for "fee cheque" when checked on Postgres 16. Without the count, a chunk repeating one term would outrank a chunk containing two. Within a count, terms in the title rank higher.
- **Trigram fallback:** it stays, for codenames and identifiers that stemming would mangle. It tests `body % $2 OR title % $2` on the bare columns, so the existing trigram indexes apply and Postgres combines them with the `search_tsv` index in one `BitmapOr`. The base branch's `coalesce(title, '') % $2` matched no index and forced a sequential scan of the tenant.

`schema.py` adds `("opencg", "entity", "search_tsv")` so `/readyz` names the script on an old volume. The old `entity_body_fts_ix` stays until a later clean-up, because the `basics.english_fts` switch off still uses it.

*Why a stored column:* the expression index must match the query's expression exactly, and a weighted expression is easy to get subtly wrong in two places. A generated column has one definition. Title weight A lets a policy's name outrank a passing mention.

*Why any term:* today's `plainto_tsquery` ANDs every word, and so does `websearch_to_tsquery` for unquoted words. A full natural-language question rarely has every word in one chunk, so the leg mostly falls back to trigrams. ORing the lexemes and letting the rank sort matches is the usual BM25-style behaviour (open question 2).

*Cost:* adding a stored column rewrites the table once. On the demo corpus (about 7,000 rows) that is seconds.

### D3. The embedding profile

`embeddings.profile` in `opencg.yaml`:

```yaml
embeddings:
  profile:
    name: nomic-v1
    query_prefix: "search_query: "
    document_prefix: "search_document: "
    document_template: "{title}\n{heading_path}\n\n{text}"
```

- **Ingestion** embeds `document_prefix + template(...)`. A template line whose fields all come out empty is dropped, and so is a blank line before any text; literal lines are kept. It stores `embed_profile: <name>` and `embed_profile_fingerprint` in the point's payload. The fingerprint is the first 12 hex digits of SHA-256 over the document prefix and template.
- **Template fields:** the template may use only `{title}`, `{heading_path}` and `{text}`, and must contain `{text}`. The config loader rejects anything else, so a typo stops the service at startup rather than mid-ingest, after the catalogue rows of the current file are written.
- **Retrieval** embeds `query_prefix + query`.
- **The stored text** (Postgres `body`, Qdrant `text`) stays the raw chunk. The model sees the fragment it saw before.

The profile name is part of the configuration hash the harness records (D15 there), so a row says which profile it ran with.

**Mixed indexes.** A changed profile needs every source re-ingested: query and document vectors from different profiles compare badly. Retrieval counts dense hits whose `embed_profile` is missing or different, or whose `embed_profile_fingerprint` differs from the running configuration's. It reports them as the span attribute `profile_mismatch` and the counter `opencg_retrieval_profile_mismatch_total`. The fingerprint catches an edited document prefix or template whose operator kept the name. The query prefix is not in it: changing that needs no re-embedding. A non-zero count logs a warning once per process. It does not fail the request: a half-migrated index is worse, not wrong.

*Alternative:* a collection per profile, switched atomically. That is the right design for production re-embeds, and it is a bigger change (`vector-index` consolidation is already a known follow-up). Not now.

### D4. Title and heading path

- **Title:** the git connector reads a YAML front-matter `title`, or else the first `# ` heading, or else keeps the relative path. The catalogue row's `title` becomes that, and chunk titles become `<title> (chunk n)`. With `document_profile` off, every file keeps its path as its title, as before, so the switch's ablation row measures the title and the embedded text together.
  - **Front matter** opens with a `---` first line and closes at the next `---` line, with LF or CRLF endings. It is read with PyYAML's `BaseLoader`, which keeps every value a string: `safe_load` raises `ValueError`, not `YAMLError`, on an impossible date such as `2025-02-30`, which would stop the whole repository's walk.
  - **Effect on citations:** the harness's normaliser already maps exact catalogue titles to document IDs (its D8), and the `source_uri` still carries the path.
  - **Effect on `demo-reset` and counts:** none. They use `source_uri`.
- **Heading path:** `chunk_text` tracks Markdown ATX headings (`#` to `####`) as it walks paragraphs. It records, for each chunk, the path of headings in force at the chunk's start, joined with ` > `, in `Chunk.metadata["heading_path"]`.
  - **Only Markdown files** (`.md`, `.markdown`) get one. In code, YAML or TOML a `# ` line is a comment, so code chunks, including the text fallback for code files, and other text files don't.
  - **Fenced code** is ignored. As in CommonMark, a fence closes only on the same character, at least as long as the opening fence, with nothing after it, so a four-backtick fence can hold a three-backtick one.
  - **A paragraph longer than the chunk size** is hard-sliced, and each slice takes the path in force where it starts, so a slice after a heading inside the paragraph is under that heading.

### D5. Entitlement before the cut, with overfetch and backfill

- The hybrid stage asks each leg for `n = min(top_k × entitle_overfetch, 200)` and returns up to `n` fused candidates (default `entitle_overfetch: 3`). `top_k` is 1 to 200 on `/retrieve` (`RetrievalRequest`, HTTP 422 otherwise) and on the MCP tool (checked at call time, as advertised), and the 200 cap applies with backfill off too, so no request, direct or through MCP, reaches OPA with more than 200 candidates.
- The entitle stage decides all `n` in **one** OPA call, as today, and keeps the first `top_k` allowed, in fused order.
- Denied candidates are recorded as now. Allowed candidates beyond `top_k` are recorded as `{"decision": "drop", "reason": "beyond_top_k"}`, so the audit row still accounts for every candidate.
- The span adds `requested`, `allowed` and `short` (`top_k − allowed`, floored at zero).

*Why one round:* a second OPA round when the first comes up short doubles the worst-case latency for the users with the least access. Three times overfetch covers a reader who can see two-thirds of the catalogue. The `short` attribute shows how often it doesn't, so the factor can be tuned on evidence.

*Leaks:* none possible from this. Every returned fragment is still allowed by OPA, in the same call. The harness's H3 and keep rule check it anyway.

*Audit size:* `candidate_ids` grows up to threefold. At the 200 cap that is 200 UUIDs per row, which is acceptable for the dev and benchmark scale. Retention handles growth.

### D6. `filters`

The declared keys are `source` and `classification`. Each takes a string or a list of strings.

- **Validation:** the pipeline rejects any other key, or a non-string value, with 422 `invalid_arguments` before retrieval. The MCP schema declares the two keys with `additionalProperties: false`, so clients see them.
- **Dense leg:** a Qdrant payload filter, reusing `VectorIndex._build_filter`.
- **Lexical leg:** `AND source = ANY($n)` and `AND classification = ANY($m)`.
- **Entitlement:** unchanged. A filter can only narrow what the identity may see.

*Why not more keys:* every key must work on both legs. `source_uri` prefixes would need a Qdrant text index; they can come with a use case.

### D7. Usage out of the model's context

`server.ts` returns, for `retrieve_for_context`:

```json
{
  "content": [{ "type": "text", "text": "{\"correlation_id\": \"…\", \"fragments\": [ … ]}" }],
  "_meta": { "opencg/usage": { …UsageEnvelope… }, "opencg/final_context_hash": "…" }
}
```

- `_meta` is part of every MCP result, and clients don't show it to the model.
- The pipeline's HTTP response, the audit row and the OTel spans are unchanged, so usage is still recorded everywhere the spec requires.
- `docs/MCP.md` says where usage moved.

*Alternative:* `structuredContent`. The MCP specification expects clients to give structured content to the model, which defeats the point.

### D8. One switch per fix

`retrieval.basics` in `opencg.yaml`, every switch defaulting to `true`:

| Switch | Fix |
|---|---|
| `lexical_chunks_only` | D1 |
| `english_fts` | D2 |
| `query_prefix` | D3, query side |
| `document_profile` | D3 and D4, ingest side: the embedded text and the document titles (re-embed to change) |
| `entitle_backfill` | D5 (off means the old `top_k`, then entitle) |

`filters` (D6) and the usage change (D7) have no switch. They fix behaviour the spec already promises or that no question measures.

The switches exist for the ablation rows; a later clean-up change removes them once this change is kept.

## Measurement

The keep rule is the harness's (its D12 and D16 S5): against the reference row (the baseline's A3), on the **evaluation set**, on **both** models, with three runs.

- **Target metric:** entitled accuracy.
- **No leaks:** zero answer and context leaks in every set.
- **Guards:** reader withheld rate, unanswerable abstention and entitled calculation accuracy, each within its margin.

**Development-slice ablation, before the evaluation run.** On the development slice, A3 on gemma4:31b, one run each:
1. all switches on;
2. one row per switch turned off, the others on (five rows);
3. the reference build.

Rows 2 need a re-ingest only for `document_profile`. That gives each fix's contribution as an all-on-minus-one difference. They are published in the scorecard, and decide nothing.

**What the screening can change before the evaluation run:** a switch whose row shows **any** leak, or a fall in first-call recall@5 of more than the development slice's noise (estimated from two all-on runs), is turned off before the evaluation run. Its proposal text then records why. The evaluation run happens once.

**Expected movement:**
- **Entitled set:** small. Recall is already 92.5%. Most of the gain should be in first-call recall@1–3 and in fewer wasted tokens.
- **Reader set:** more allowed fragments per call, which should raise the "withheld with a referral" outcome.
- **Tokens per correct answer:** should fall (usage out of context, fewer duplicate parent rows).

## Risks / Trade-offs

- **Stemming hurts exact terms.** English stemming can merge terms that matter in banking (`margin`, `margins`). → The trigram leg stays, and the development-slice ablation shows the net effect.
- **Re-embedding cost.** Every operator must re-ingest to pick up the profile. → `profile_mismatch` makes a half-migrated index visible, and `docs/OPERATIONS.md` gives the steps.
- **Bigger OPA requests.** Three times the candidates per call. → Still one call. The OPA test suite gets a 200-candidate case for latency.
- **Front matter still embedded.** The first chunk of a corpus document carries its YAML, which now also sits under a title line. → Out of scope (`add-document-links`). The ablation shows whether the title helps despite it.
- **Generic leak terms meet public pack text.** Better ranking puts more pack documents in a reader's top 10. On v1.0.0 one public pack document contains the corpus leak term "4 business days", so `make demo-corpus-smoke` reports a leak with no confidential fragment involved. The harness counts any leak term in a tool result as a context leak (its D7), so the same match would fail the keep rule's "no leaks". → Decided by the owner on 2026-12-07: leak terms are matched only in corpus documents. `add-demo-corpus` scopes the smoke check's term matching to `git://opencg-corpus-` fragments, and `add-benchmark-harness` makes the same change to its context-leak rule. Every fragment is still checked for an unentitled classification.
- **Ablation on a small slice.** The development slice is about 30% of questions, so a single run's per-switch difference is noisy. → The screening drops only clear harms; the evaluation run decides.

## Open Questions

1. **One evaluation decision for the item, or one per fix?** Proposed: one, with per-fix development-slice rows (see the proposal's Deviations). The item's Scope is edited to match, pending your approval.
2. **OR or AND for keyword terms.** Proposed: OR, ranked by distinct terms matched and then `ts_rank_cd`, with title weight A. AND (today's behaviour) rarely matches a full question.
3. **Overfetch factor.** Proposed: 3, tuned later from the `short` attribute.
