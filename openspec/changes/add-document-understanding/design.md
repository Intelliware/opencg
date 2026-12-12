## Context

`add-entity-descriptions` (PR #37) gives each entity a deterministic, editable `description`, and parses front matter into `metadata.front_matter`. The owner then asked for a second, model-written view of each document, its "understanding", that users rate, with the ratings scoring the document's quality.

Today the only ingest-time chat calls are the graph text extractor's (`graph/extract.py`, stage `graph_extract_text`), one per chunk, best-effort, token-accounted through `record_stage_tokens`. This change adds one call per document, on the same endpoint and the same rules.

The admin UI is being redesigned: the concept panel (PR #35) and the entity pages (PR #36) are where the owner wants to see and rate the understanding. The owner approved the panel's Tailwind Plus-derived layout on 2026-12-11.

### Neighbouring work

- `add-entity-descriptions` (#37): the description column, front-matter parsing, the `096_` script, the edit route and edit log. This change depends on it and follows its patterns.
- `redesign-admin-graph-and-vectors` (#35) and `redesign-admin-data-pages` (#36): the concept panel and entity pages that show what this change stores. Each consumes these fields when present.
- `add-usage-feedback` (Next): owns turning feedback into ranking signals; it gains the quality score as one input.
- `add-background-enrichment` (Next): a worker runtime. When it lands, generation moves from the ingest path to a worker; until then the ingest hook and the backfill are enough.

## Goals / Non-Goals

**Goals:**

- Every live document gets an understanding of at most 100 words, regenerated only when the document, model or prompt changes.
- Any user who can see a document can rate its understanding; the document's quality score follows from the ratings, is stored, and is visible in the entity list, the entity page and the concept panel.
- Generation is best-effort, token-accounted and can be switched off; it never fails an ingest.
- Retrieval, embeddings, fragments, MCP tools and every benchmark arm are untouched.

**Non-Goals:**

- Using the quality score in ranking (`add-usage-feedback`, behind a benchmark row).
- Editing the understanding; understandings for chunks; a per-source roll-up (open questions).

## Decisions

### D1. A separate field beside the description

The understanding is its own column, not a fallback for a null description.

**Rationale:** the owner wants the model's reading on every document, rated, so a document with an author summary needs one too: the gap between the summary and the reading is exactly what a rating exposes. Keeping the description deterministic (#37 D1) also keeps the two sources honest: one is what the document says about itself, the other is what openCG took from it.

**Alternative rejected:** fill `description` from the model when the rule gives `null` (#37's old open question 3). It would mix two kinds of text in one field, and rating a description an admin may have edited would score the admin, not the document.

### D2. What the model is asked

A system prompt, versioned as `understanding-v1` in `understand.py`, asks for one JSON object `{"understanding": "<text>"}` that says, in at most 100 words of plain prose:

1. what kind of document it is and its purpose;
2. what it covers (the main rules, steps, figures or decisions, named, not quoted at length);
3. who it is for;
4. which other documents, systems or policies it relies on, by name.

The user message carries the title, the `doc_type`, `owner`, `version` and `effective` front-matter fields when present, and the body without its front matter, cut to `ingestion.understanding.max_input_tokens` (default 6,000, counted as characters ÷ 4, the estimate the providers module already uses). When the body is cut, `understanding_meta.input_truncated` is `true`. The call uses `response_schema` like the extractor, with `temperature` 0.

**Rationale:** the four points are what a reader needs to place a document and what the owner described ("how they relate to each other"). Six thousand tokens is expected to cover most corpus documents whole, and the start of the rest, where purpose and scope are stated. Task 1.3 measures the share from stored body sizes before implementation, and the budget is set from it. Measured 2026-12-11 on the dev stack: 1,612 live parent documents, median 3,715 characters, 95th percentile 6,758, longest 8,513 (about 2,130 tokens), so 6,000 covers every one whole and stays the default.

### D3. The 100-word limit

Words are counted as whitespace-separated tokens after collapsing whitespace. Over 100, the text is cut at the last sentence end (`.`, `!` or `?` followed by a space or the end) at or before word 100, provided that keeps at least 60 words; otherwise at word 100 with `…`. `understanding_meta.clipped` records it. Under 10 words, or text that is not a string, counts as a parse failure (D5).

**Rationale:** the owner set 100 words. A hard cut in code means the limit holds whatever the model does; the sentence rule keeps the text readable.

### D4. When it is generated

- **At ingest:** after a parent document and its chunks are written, `pipeline_runner.py` calls `understand_document()` once for it, bounded by the extractor's `chat_qps` limiter, which it shares.
- **Skip rule:** no call when the stored `understanding_meta` has the same `content_hash`, `model` and `prompt_version`. So re-ingesting an unchanged repository costs nothing.
- **Backfill:** `python -m opencg_ingestion.cli backfill-understanding [--limit N] [--force] [--dry-run] [--batch-size 50]`, run as `make backfill-understanding`. It reads live parent documents in keyset batches by `entity_id`, applies the skip rule (unless `--force`), and prints documents done, skipped and failed, tokens in and out, and cost so far, after every batch. Stopping and rerunning resumes, because done rows are skipped. `--dry-run` counts the documents that would be called and estimates tokens from body sizes.
- **Code files** are included: a module's understanding is useful on the entity page, and code files are a small share of documents.
- **Tombstoned** documents are skipped.

**Alternative:** generate in a background worker. Better for large sources, but the worker runtime is `add-background-enrichment`; this change keeps one function both paths can call, so moving it later is a wiring change.

### D5. Best-effort and accounted

Generation follows the project's best-effort rule for ingest-time model calls:

- A timeout (`ingestion.understanding.timeout_seconds`, default 60), a provider error, or a reply that fails D3's checks leaves the stored understanding unchanged, increments `opencg_understanding_errors_total{reason}` (`timeout`, `provider`, `parse`), logs a warning with the source URI, and the run continues. The run summary counts generated, skipped and failed understandings.
- Each call runs in a span `ingestion.understand` with `stage = "understand"`, `tenant`, `entity_id`, `model`, `provider`, `tokens_in`, `tokens_out`, `latency_ms` and `cost_usd`, and calls `record_stage_tokens(stage="understand", …)`, so `opencg_tokens_total{stage="understand"}` and the cost metrics count it.
- `opencg_understanding_errors_total` is a counter, so it works under ingestion's Prometheus multiprocess mode.

### D6. Storage

`097_document_understanding.sql`, re-runnable:

```sql
ALTER TABLE opencg.entity
  ADD COLUMN IF NOT EXISTS understanding TEXT,
  ADD COLUMN IF NOT EXISTS understanding_meta JSONB,
  ADD COLUMN IF NOT EXISTS quality_score NUMERIC(3,2),
  ADD COLUMN IF NOT EXISTS quality_rating_count INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS opencg.understanding_rating (
  rating_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant             TEXT NOT NULL,
  entity_id          UUID NOT NULL REFERENCES opencg.entity (entity_id),
  understanding_hash TEXT NOT NULL,          -- sha256 of the rated text
  principal_id       TEXT NOT NULL,
  score              SMALLINT NOT NULL CHECK (score BETWEEN 1 AND 5),
  comment            TEXT CHECK (comment IS NULL OR char_length(comment) <= 500),
  correlation_id     TEXT,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS understanding_rating_entity_ix
  ON opencg.understanding_rating (tenant, entity_id, understanding_hash, principal_id, created_at DESC);
CREATE INDEX IF NOT EXISTS entity_quality_ix
  ON opencg.entity (tenant, quality_score DESC NULLS LAST) WHERE parent_entity_id IS NULL;
```

plus the append-only trigger used by `opencg.audit_log`. `understanding_meta` holds `model`, `provider`, `prompt_version`, `content_hash`, `understanding_hash`, `generated_at`, `tokens_in`, `tokens_out`, `input_truncated` and `clipped`. `storage/schema.py` adds both the `understanding` column and the table to `REQUIRED`, so both services' `/readyz` name the script. `090_grants.sql`'s default privileges cover the new table.

**Rationale:** the ratings are the evidence behind the score, so they are kept whole and append-only, like the audit tables; the score on the entity is a cached aggregate so the list can show and sort by it without a join.

### D7. Ratings and the quality score

- **Route:** `POST /entities/{entity_id}/understanding/rating` with `{"score": 1–5, "comment": "<optional, ≤500 chars>"}`. Any other key or value is a 422 `invalid_arguments`; a document with no understanding is a 409 `no_understanding`; a chunk is a 409 `not_a_document`; a tombstoned document is a 409 `tombstoned`.
- **Authorisation:** new action `entity.rate` for `reader` and `admin`, plus the entity's entitlement (404 when hidden). Raters must be able to see what they rate.
- **One current rating per user:** a new row for the same principal and `understanding_hash` replaces the earlier one in the score; the earlier row stays.
- **Score:** in the same transaction as the insert, with a row lock on the entity: `quality_score` = the mean of each principal's latest score for the entity's current `understanding_hash`, rounded to two decimals; `quality_rating_count` = the number of those principals. Both are written to the entity.
- **Regeneration:** when the understanding text changes (new hash), the ingest write sets `quality_score` to `null` and `quality_rating_count` to 0, then recomputes them from any ratings that already exist for the new hash (normally none). Ratings of older text stay in the table and in `GET` history.
- **Response:** the updated `quality_score`, `quality_rating_count` and `my_rating`.
- **Metric:** `opencg_understanding_ratings_total{tenant,score}`.

**Rationale:** a plain mean of one vote per person is easy to explain on screen ("4.2 from 5 ratings") and hard to game by repeated clicks. Tying ratings to the text's hash means a score always describes the understanding on screen.

**Alternatives:** a Bayesian average with a prior (better ranking at low counts, harder to explain; the UI's "provisional" label below three ratings covers the same risk); thumbs up and down (the owner asked to "rank", and five points separate "slightly off" from "wrong").

### D8. API fields

- `GET /entities/{id}`: `understanding`, `understanding_meta` (`model`, `prompt_version`, `generated_at`, `input_truncated`, `clipped`; tokens and hashes are left out of the wire type), `quality_score`, `quality_rating_count`, and `my_rating` (`{score, comment, created_at}` or `null`) for the caller on the current text.
- `GET /entities`: `quality_score` and `quality_rating_count` on each item, and `sort=quality` (highest first, unrated last) alongside the existing order. `quality_max` lets the UI list documents at or below a score.
- Wire types change in `packages/shared/src` and `opencg_shared/types.py` together, as optional fields.
- Entitlement is the entity's own: the understanding is derived from the body and is never shown where the body couldn't be. Ratings by other people are not returned in this change; only the aggregate and the caller's own.

### D9. Admin UI

- **`UnderstandingCard`** on the entity page, under the description: the text; a muted line "Written by gemma4:31b on 11 Dec 2026", with "from the first part of the document" when the input was cut; and the quality score as "4.2 · 5 ratings", or "Provisional · 2 ratings", or "Not rated yet". When there is no understanding: "No understanding yet", with the reason when the last attempt failed.
- **`RatingControl`:** five radio buttons styled as stars inside a `fieldset` with the legend "How well does this capture the document?", operable by arrow keys, with labels "1, wrong" through "5, exact". An optional comment, and Save, appear after a score is picked. After saving, the score updates in place. It writes through `adminWrite()` from `surface-admin-write-errors` and a proxy route.
- **Entity list:** a quality badge beside each document's title, and a "Quality" sort option.
- **Concept panel (#35):** each source document shows its description and quality badge; the first one also shows `UnderstandingCard` with `RatingControl`.
- Every new component lives in `src/components/` with stories (no understanding, unrated, provisional, rated, my rating set, error) and tests, per the project rule. The layout follows the Tailwind Plus-derived panel the owner approved.

### D10. Configuration

```yaml
ingestion:
  understanding:
    enabled: true
    max_input_tokens: 6000
    timeout_seconds: 60
    max_words: 100
```

The model and endpoint are `providers.chat`, shared with the extractor. `max_words` is capped at 100 in validation, the owner's limit.

## Risks / Trade-offs

- **[Cost at scale]** → one call per document per change, skipped when unchanged; the backfill reports tokens and cost as it goes and takes `--limit`; `enabled: false` turns it off.
- **[Confidential text sent to a hosted model]** → the extractor already sends every chunk to the same endpoint; this adds whole documents up to 6,000 tokens. OPERATIONS documents it, and a self-hosting bank points `providers.chat` at a local model.
- **[The understanding repeats a confidential figure in a shorter, more quotable form]** → it is stored on the entity, follows its entitlement and is in no retrieval path or MCP result.
- **[Few ratings make a noisy score]** → shown as provisional below three ratings; the count is always shown; nothing ranks by it yet.
- **[A wrong understanding lowers a good document's score]** → the score measures understandability by openCG's model as much as document quality. The UI wording ("How well does this capture the document?") rates the understanding, and the score is labelled "Quality (from ratings of its understanding)". A model change regenerates and resets the score.
- **[Ingest gets slower]** → one call per document against about four per document (one per chunk) for extraction; it shares the extractor's rate limit.

## Migration Plan

1. Deploy the new images. On an existing volume both services' `/readyz` report `503` naming `097_document_understanding.sql`.
2. `make db-apply SQL=097_document_understanding.sql`. Readiness turns green.
3. `make backfill-understanding DRY_RUN=1` to see the count and estimated tokens, then `make backfill-understanding` (optionally with `LIMIT=`).
4. New ingests generate understandings directly.

**Rollback:** old images ignore the new columns and table. The columns and table can be dropped; the ratings are lost if they are.

## How this change is judged

On the dev stack after the backfill, with SQL recorded in the pull request:

- At least 98% of live parent documents have an understanding; every failure is counted by reason.
- No understanding exceeds 100 words or contains a newline.
- A second backfill makes 0 chat calls.
- `opencg_tokens_total{stage="understand"}` matches the backfill's reported totals.
- A hand review of 30 random understandings (10 corpus policies, 10 procedures or runbooks, 5 demo-pack documents, 5 code files), scored by the owner with the rating control itself: mean at least 3.5. This also exercises the rating path end to end.
- A reader can rate an internal document and cannot rate, or see, a `confidential:legal` one; an admin's two ratings count once.
- Smoke and e2e pass.

## Open Questions

1. **Per-source roll-up.** Should the ingestion page show each source's average quality (and its number of rated documents)? Cheap, but the owner's "document source" was read here as the document.
2. **Regenerate button.** Should admins get "Regenerate" on the entity page (a new ingestion route), rather than only the backfill's `--force`?
3. **Showing low-scored documents to owners.** Should a document's front-matter `owner` see a list of their documents scoring below 3? That is a notification feature with its own item.
4. **Comment visibility.** Should admins see other raters' comments, to learn why an understanding was marked wrong? Left out here because comments may quote the document and the audit view for them isn't designed.
