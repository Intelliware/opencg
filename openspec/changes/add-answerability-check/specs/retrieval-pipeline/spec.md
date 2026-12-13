## ADDED Requirements

### Requirement: Coverage signal switch

When `retrieval.coverage.enabled` is true, `/retrieve` SHALL return a `coverage` object that reports how well the returned fragments support the query. When it is false (the default), `coverage` SHALL be `null` and the pipeline MUST NOT run the coverage query. Coverage MUST be computed only from the query and the fragments the response returns, after entitlement and the token budget, and MUST NOT make a model call.

#### Scenario: Off by default

- **WHEN** `/retrieve` runs with the default configuration
- **THEN** the response's `coverage` is `null`
- **AND** no coverage query runs, and `usage.by_stage` has no `coverage` entry

#### Scenario: Denied and trimmed candidates don't count

- **WHEN** coverage is on, other fragments are returned, and the only candidates containing "Kestrel" were denied by policy or dropped by the token budget
- **THEN** `terms` lists `Kestrel` with `fragments: 0`

#### Scenario: No model call

- **WHEN** coverage is on and `/retrieve` completes
- **THEN** the request makes the same model calls as with coverage off: one query embedding
- **AND** the `coverage` entry in `usage.by_stage` has no model, no provider and zero tokens

### Requirement: Coverage terms

With fragments returned, `terms` SHALL list the query's content words in query order as `{"term", "fragments"}`: the word as typed, and how many returned fragments contain it in their title or text. Matching SHALL always use Postgres's `english` configuration (no stop words, one entry per stem, hyphenated words and URLs by their parts), with at most `retrieval.coverage.max_terms` (default 32) words. With no fragment returned, `terms` SHALL be empty.

#### Scenario: A term no fragment contains

- **WHEN** coverage is on and the query is "What is the Kestrel fee for returned cheques?", and the returned fragments mention fees and returned cheques but not Kestrel
- **THEN** `terms` lists `Kestrel` with `fragments: 0` and `fee`, `returned` and `cheques` each with at least 1

#### Scenario: Stop words and hyphenated words

- **WHEN** coverage is on and the query is "How are risk-weighted assets computed?"
- **THEN** `terms` lists `risk`, `weighted`, `assets` and `computed`, and no stop word
- **AND** a fragment containing "risk weighted assets are computed" supports all four

#### Scenario: A URL in the query

- **WHEN** coverage is on and the query contains `https://intranet.example/kpi`
- **THEN** `terms` lists its host and path as separate terms, not the whole URL as a third

#### Scenario: Too many terms

- **WHEN** coverage is on and the query has more content words than `max_terms`
- **THEN** `terms` lists the first `max_terms` of them, in query order

### Requirement: Coverage strength

Coverage SHALL report `term_coverage`, the share of `terms` with at least one fragment (`null` when `terms` is empty), and `top_dense_score`, the highest dense-search similarity among the returned fragments (`null` when none came from dense search).

#### Scenario: Keyword-only fragments

- **WHEN** coverage is on and every returned fragment came from keyword search alone
- **THEN** `top_dense_score` is `null`, and `level` depends on the terms alone

#### Scenario: Stop-word-only query

- **WHEN** coverage is on, fragments are returned, the query has no content words, and `top_dense_score` is at or above `min_dense_score`
- **THEN** `terms` is empty, `term_coverage` is `null`, and `level` is `strong`

### Requirement: Coverage level

`level` SHALL be `none` when no fragment is returned; otherwise `weak` when `term_coverage` is below `retrieval.coverage.min_term_coverage` (default 0.5), when `top_dense_score` is below `retrieval.coverage.min_dense_score` (default 0.5; `null` turns the test off), or when neither test applies; otherwise `partial` when any term has no fragment; otherwise `strong`. A `null` value SHALL skip its own test.

#### Scenario: Partial coverage

- **WHEN** coverage is on and three of the query's four content words appear in a returned fragment, and `top_dense_score` is at or above `min_dense_score`
- **THEN** `term_coverage` is 0.75 and `level` is `partial`

#### Scenario: Every term supported

- **WHEN** coverage is on and every content word of the query appears in at least one returned fragment, and `top_dense_score` is at or above `min_dense_score`
- **THEN** `level` is `strong`

#### Scenario: Most terms unsupported

- **WHEN** coverage is on and fewer than half of the query's content words appear in any returned fragment
- **THEN** `level` is `weak`

#### Scenario: Weak dense similarity

- **WHEN** coverage is on, every term is supported, and `top_dense_score` is below `min_dense_score`
- **THEN** `level` is `weak`

#### Scenario: No evidence either way

- **WHEN** coverage is on, fragments are returned, the query has no content words, and every returned fragment came from keyword search alone
- **THEN** `term_coverage` and `top_dense_score` are both `null`, and `level` is `weak`

#### Scenario: No test applies with the dense test off

- **WHEN** coverage is on with `min_dense_score` set to `null`, fragments are returned, and the query has no content words
- **THEN** `level` is `weak`

#### Scenario: Dense test turned off

- **WHEN** coverage is on with `min_dense_score` set to `null`, and every term is supported
- **THEN** `level` is `strong` whatever `top_dense_score` is

#### Scenario: No fragments

- **WHEN** coverage is on and no fragment is returned, either because nothing matched or because the caller was denied every candidate
- **THEN** `level` is `none`, `terms` is empty and `term_coverage` is `null`
- **AND** no coverage query runs

### Requirement: Coverage note

Coverage SHALL carry `note`: `null` when the level is `strong`; otherwise one or two short sentences that name, in double quotes, each term with no fragment (when there is any), and say to answer that the answer can't be found rather than guess or give a nearby value. The note MUST quote only the caller's words, never fragment text. It MUST be the same for a `none` result whether nothing matched or every candidate was denied.

#### Scenario: Note names the missing term

- **WHEN** coverage is on and `level` is `partial` because no fragment contains "Kestrel"
- **THEN** `note` contains `"Kestrel"` and no fragment text

#### Scenario: Strong has no note

- **WHEN** coverage is on and `level` is `strong`
- **THEN** `note` is `null`

#### Scenario: Same note when everything is denied

- **WHEN** coverage is on and one call returns no fragments because nothing matched, and another because every candidate was denied
- **THEN** both responses have the same `note`

### Requirement: Coverage is best effort

If the coverage query fails, `/retrieve` SHALL still succeed with its fragments and `coverage: null`, and the audit row SHALL be written as for any successful call.

#### Scenario: Coverage query fails

- **WHEN** coverage is on and the coverage query raises an error
- **THEN** `/retrieve` returns 200 with its fragments and `coverage: null`
- **AND** the audit row's outcome is `ok`

### Requirement: Coverage tracing and stage usage

When coverage is on, each `/retrieve` call that reaches assembly SHALL emit a `pipeline.coverage` span with `level`, `terms` (a count), `supported_terms` and any non-null `top_dense_score`, observe `opencg_stage_latency_seconds{stage="coverage"}`, and add a `coverage` entry to `usage.by_stage`, also when the query fails. On failure the span SHALL carry `level = "unavailable"` and `error.reason` instead of the counts, and the logged warning SHALL leave out the query text.

#### Scenario: Span and stage

- **WHEN** coverage is on and a `/retrieve` call returns `level: partial`
- **THEN** a `pipeline.coverage` span has `level = "partial"`
- **AND** `usage.by_stage` has a `coverage` entry

#### Scenario: Failure traced

- **WHEN** coverage is on and the coverage query fails
- **THEN** the `pipeline.coverage` span has `level = "unavailable"` and `error.reason` set
- **AND** `usage.by_stage` still has a `coverage` entry

### Requirement: Coverage level counter

When coverage is on, each `/retrieve` call that reaches assembly SHALL increment `opencg_retrieval_coverage_total{tenant,level}` once, where `level` is the coverage level, or `unavailable` when the coverage query failed.

#### Scenario: Level counted

- **WHEN** coverage is on and a `/retrieve` call returns `level: partial` for tenant `default`
- **THEN** `opencg_retrieval_coverage_total{tenant="default",level="partial"}` increases by 1

#### Scenario: Failure counted

- **WHEN** coverage is on and the coverage query fails
- **THEN** `opencg_retrieval_coverage_total{tenant="default",level="unavailable"}` increases by 1
