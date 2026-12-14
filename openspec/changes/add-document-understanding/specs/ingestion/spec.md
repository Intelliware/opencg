## ADDED Requirements

### Requirement: Document understanding

When `ingestion.understanding.enabled` is on and a chat endpoint is configured, ingestion SHALL generate an understanding for each live parent document after the document and its chunks are written, by one call to `providers.chat` with the `understanding-v1` prompt. The input SHALL be the title, the `doc_type`, `owner`, `version` and `effective` front-matter fields when present, and the body without front matter, cut to `ingestion.understanding.max_input_tokens`. Chunks MUST NOT get an understanding. The stored text MUST be plain prose of at most 100 words with no newline.

#### Scenario: New document

- **WHEN** a Markdown policy is ingested for the first time with the switch on
- **THEN** its entity row has an `understanding` of at most 100 words
- **AND** `understanding_meta` records the model, `prompt_version = "understanding-v1"`, the document's `content_hash` and `generated_at`

#### Scenario: Chunks get none

- **WHEN** the same document's chunks are read
- **THEN** each has `understanding` null

#### Scenario: Long document

- **WHEN** a document's body is longer than `max_input_tokens`
- **THEN** the call receives the first `max_input_tokens` of the body
- **AND** `understanding_meta.input_truncated` is true

#### Scenario: Switch off

- **WHEN** `ingestion.understanding.enabled` is false
- **THEN** no understanding call is made and stored understandings are left as they are

### Requirement: Understanding word limit

Ingestion SHALL cut a reply of more than `max_words` words (at most 100) at the last sentence end within the limit when that keeps at least 60 words, and otherwise at the limit with an ellipsis, and SHALL record `understanding_meta.clipped`. A reply that is not a string or has fewer than 10 words MUST be treated as a parse failure.

#### Scenario: Over the limit

- **WHEN** the model returns 130 words with a sentence ending at word 92
- **THEN** the stored understanding is the first 92 words
- **AND** `clipped` is true

#### Scenario: Too short

- **WHEN** the model returns "A policy."
- **THEN** nothing is stored and the failure is counted with reason `parse`

### Requirement: Understanding regenerated only on change

Ingestion SHALL skip the understanding call when the stored `understanding_meta` has the document's current `content_hash`, model and prompt version.

#### Scenario: Unchanged re-ingest

- **WHEN** a repository is re-ingested with no file changed and the same model
- **THEN** no understanding call is made

#### Scenario: Changed document

- **WHEN** a document's content changes and it is re-ingested
- **THEN** a new understanding is generated for it

### Requirement: Understanding generation is best-effort and accounted

A timeout, provider error or parse failure MUST NOT fail the ingest. It SHALL leave the stored understanding unchanged, increment `opencg_understanding_errors_total{reason}` with `timeout`, `provider` or `parse`, and log a warning naming the source URI. Every call SHALL emit a span with stage `understand`, model, provider, tokens in and out, latency and cost, and SHALL increment `opencg_tokens_total` with `stage="understand"`.

#### Scenario: Provider times out

- **WHEN** the chat call exceeds `ingestion.understanding.timeout_seconds` for one document
- **THEN** the run completes and the document's chunks are indexed
- **AND** `opencg_understanding_errors_total{reason="timeout"}` increases by 1

#### Scenario: Tokens are counted

- **WHEN** an understanding is generated with 1,800 tokens in and 140 out
- **THEN** `opencg_tokens_total{stage="understand",direction="in"}` increases by 1,800 and `direction="out"` by 140

### Requirement: Understanding backfill

The ingestion CLI SHALL provide `backfill-understanding` with `--limit`, `--force`, `--dry-run` and `--batch-size`, run by `make backfill-understanding`. It SHALL process live parent documents from stored bodies in keyset batches, apply the skip rule unless `--force`, print generated, skipped and failed counts with tokens and cost after each batch, and resume where it stopped when rerun. `--dry-run` MUST make no chat call and SHALL print the number of documents to call and an estimate of input tokens. It MUST refuse to start, naming `097_document_understanding.sql`, when the `understanding` column is missing.

#### Scenario: Second run

- **WHEN** the backfill runs twice with no document changed
- **THEN** the second run makes no chat call

#### Scenario: Interrupted run

- **WHEN** the backfill is stopped after 200 documents and started again
- **THEN** it does not call the model again for those 200

#### Scenario: Dry run

- **WHEN** `make backfill-understanding DRY_RUN=1` runs
- **THEN** it prints the document count and token estimate and makes no chat call
