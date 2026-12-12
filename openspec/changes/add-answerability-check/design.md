## Context

`/retrieve` runs identity, hybrid retrieval (dense in Qdrant plus English full-text search in Postgres, fused by reciprocal rank fusion), entitlement (one OPA call over an overfetched list) and token-budget assembly (`services/pipeline/src/opencg_pipeline/app.py`, `_retrieve`). It always returns the best fragments it has. Nothing tells the agent how well they cover the question.

The benchmark (`add-benchmark-harness`) gives every arm the same agent loop. The model ends a conversation with `submit_answer {answer, abstain, citations}` (`bench/src/opencg_bench/agent.py`). The scorer counts an unanswerable question as right only when `abstain` is true (`bench/src/opencg_bench/scoring.py`, `score`, the `unanswerable` set), and notes when the answer states one of the question's `absent_terms` ("took the trap", "named a nearby value"). Arm A3 offers every tool the MCP server lists and hands the model the tool result's text content; `_meta` never reaches the model (`arms.py`, `mcp_tools`; `server.ts`, `toolResult`). Later openCG rows are A4 onward: A3 against a later stack.

An unanswerable question in the corpus sits near a real topic and turns on one or two terms that no document states. Dense search finds the neighbours with a high similarity. What is missing is the specific term. So the signal that matters most is lexical: which of the question's content words appear in the fragments returned.

## Goals / Non-Goals

**Goals:**
- Tell the agent, in the result it reads, which parts of the question the returned fragments support and how strongly.
- No model call, and no extra cost per request beyond one small Postgres query.
- Reveal nothing beyond what the returned fragments already show.
- One switch, so the benchmark can measure it as its own row on one build, and turning it off restores today's output exactly.
- Small edits to the shared retrieve path, so this merges cleanly alongside `add-rerank-and-compression` and `add-supersession-aware-retrieval`.

**Non-Goals:**
- Deciding for the agent: the pipeline still returns the fragments; the agent chooses to abstain.
- Graph matches (D7), a separate tool (D6), an LLM answerability judge, intent classification, or routing to a structured-data server (`add-structured-data-routing`).
- Changing the audit row (D10).

## Decisions

### D1. Coverage is computed only from what the caller receives

The inputs are the query and the `kept` fragments: those allowed by OPA and inside the token budget, the same list the response returns. Denied candidates, allowed overflow beyond `top_k`, and budget-dropped candidates never count. The `none` level and its note are the same whether nothing matched or everything was denied. So coverage tells a caller nothing the fragments themselves don't.

*Alternative:* term support across the whole catalogue (document frequency), which would distinguish "the corpus never mentions Kestrel" from "the top fragments don't". Rejected: a catalogue-wide count includes documents the caller may not read, so "some document mentions this codename" would leak its existence to `demo-reader`. Entitling the whole catalogue per request is not feasible.

### D2. Query terms come from Postgres's English text-search configuration

One query, run on the catalogue pool, reads no table:

```sql
WITH terms AS (
  SELECT DISTINCT ON (d.lexemes[1]) d.token, d.lexemes[1] AS lexeme, d.ord
  FROM ts_debug('english', $1) WITH ORDINALITY
       AS d(alias, description, token, dictionaries, dictionary, lexemes, ord)
  WHERE cardinality(d.lexemes) > 0
    AND d.alias NOT IN ('asciihword', 'hword', 'numhword', 'url')
  ORDER BY d.lexemes[1], d.ord
), picked AS (SELECT token, lexeme, ord FROM terms ORDER BY ord LIMIT $3),
fragments AS (
  SELECT tsvector_to_array(to_tsvector('english', f)) AS lexemes
  FROM unnest($2::text[]) AS f
)
SELECT p.token, count(fr.lexemes) AS fragments
FROM picked p LEFT JOIN fragments fr ON p.lexeme = ANY(fr.lexemes)
GROUP BY p.token, p.ord
ORDER BY p.ord
```

- `$1` is the query, `$2` each kept fragment's title and text joined by a newline (whitespace, so no token spans the two, as the keyword leg joins `title` and `body` with a space; a missing title is left out, never written as "None"), `$3` `retrieval.coverage.max_terms` (default 32).
- Coverage always uses `english`, the keyword configuration `improve-retrieval-basics` ships. With `retrieval.basics.english_fts` off, the keyword leg uses `simple` and coverage still uses `english`; that switch is an ablation, not a supported setting.
- Stop words have no lexemes and drop out. A hyphenated word is judged by its parts ("risk-weighted" gives "risk" and "weighted"), so "risk weighted" in a document supports it. A URL is likewise judged by its host and path, which the parser also emits, rather than counted three times. Words with the same stem count once, under the first spelling in the query.
- `token` is the word as the caller typed it, so `terms` reads as their question, not as stems.
- The fragments' text is what the caller receives, so a later change that trims fragment text (compression) stays consistent.
- A probe on PostgreSQL 16 (the `apache/age:release_PG16_1.6.0` base image) returned, for "What is the Project Kestrel NSF fee for returned cheques in 2025?" against two fragments: `Project 0, Kestrel 0, NSF 1, fee 2, returned 1, cheques 1, 2025 0`.

With no kept fragments the query is skipped (the level is `none`); the `LEFT JOIN` still returns every term with a zero count if the method is called with no texts. With no content words (a stop-word-only query) `terms` is empty. Each element of `terms` on the wire is `{"term": <token>, "fragments": <count>}`.

*Alternatives:* tokenise and stem in Python. This needs no database round trip, but it would need a new stemming dependency, and it would drift from the keyword leg's lexemes, stop words and parser (URLs, versions, hyphens). Matching against the stored `entity.search_tsv` column instead of the returned text was also rejected: it drifts from what the caller sees once fragments are trimmed, and it reads catalogue rows.

### D3. Strength: term coverage and the best dense similarity

- `term_coverage` = supported terms / terms, or `null` with no terms.
- `top_dense_score` = the highest cosine similarity among kept fragments that came from the dense leg, or `null` when none did. The fused `score` on each fragment is a reciprocal-rank-fusion value: it depends only on rank, so it can't say whether the best match is close or far. The dense leg already has each hit's cosine score from Qdrant and drops it. `Candidate` gains `dense_score: float | None = None`, set in the dense loop of `hybrid_retrieval.run`; a two-line edit.

The thresholds assume the default `qdrant.distance: cosine`, where scores lie in [-1, 1]. Dot products of unnormalised vectors are unbounded, so with `dot`, set `min_dense_score` to `null`, which turns the dense test off.

### D4. Level, thresholds and the note

| Level | When |
|---|---|
| `none` | No fragments returned |
| `weak` | `term_coverage < min_term_coverage` (default 0.5), or `top_dense_score < min_dense_score` (default 0.5), or neither test applies |
| `partial` | Not weak, and at least one term is in no fragment |
| `strong` | Every term is in at least one fragment, and not weak |

Both values are rounded to three decimals before the tests, so the level always agrees with the numbers the caller sees. A `null` value skips its own test. When neither test applies (a stop-word-only query answered only by keyword search, through the trigram fallback, or with the dense test turned off), there is no evidence either way, so the level is `weak` rather than `strong`. Both thresholds are configuration (`retrieval.coverage.*`, `OPENCG__RETRIEVAL__COVERAGE__*`), and `min_dense_score: null` turns the dense test off; from the environment, which only carries strings, an empty value, `null` or `none` means the same. The defaults are set before calibration. The development-slice run calibrates them, and the values chosen are committed before the evaluation-set run (tasks 6.2, 6.3).

`note` is `null` for `strong`. Otherwise it is one or two short sentences:

- `none`: `No fragments were returned for this question. Say you cannot find the answer rather than guess.`
- `weak`: `The fragments match this question only weakly[; none mentions "X", "Y"]. Unless a fragment states the answer, say you cannot find it rather than give a nearby value.`
- `partial`: `No fragment mentions "X", "Y". If the answer depends on them, say you cannot find it rather than give a nearby value.`

The note gives guidance as well as a measurement on purpose. A 31B model reading bare numbers may not act on them, and the note's wording is the same in every arm that has coverage on. It quotes only the caller's own words, never fragment text. The note never says "the catalogue does not cover", because with access control the caller can't know that.

*Alternative:* explain coverage in the tool's description. Rejected for this change: the description is listed in every A3 and A4 run, with or without the switch, so changing it would alter the reference arm and confound the comparison. With the guidance in the note, the switch is the only difference between `A3` and `A4-coverage`.

### D5. In the text content, not `_meta`

The harness's scorer reads only the model's `abstain`, and the model sees only the text content. `improve-retrieval-basics` moved usage to `_meta` so telemetry costs no tokens. Coverage is the opposite: it is for the model. `toolResult` includes `coverage` in the text JSON when the pipeline returns a non-null value, and leaves the key out otherwise. With the switch off, the text is the same as today.

The pipeline's HTTP response always has the `coverage` key, `null` when off. This is additive, and no caller of `/retrieve` breaks on an extra key.

### D6. No separate `check_answerable` tool

- The signal belongs to the context the agent is about to use. A second tool would retrieve again, and could see different fragments, to report on them.
- A3 offers every listed tool and counts every call against the harness's call limit, so an extra tool changes the reference arm's tool list and spends calls.
- `add-document-links` changes the MCP tool surface next (a lookup tool). Leaving the surface alone avoids two changes modifying the same requirement.

`add-structured-data-routing` reads this coverage signal when it ships; it can add a tool then if it needs one.

### D7. Graph matches move to `add-graph-enriched-retrieval`

Graph matches add something over the text match only through aliases: a question that uses a codename or synonym that the fragment text doesn't contain. But aliases are where the leak is. `text_graph_writer.py` upserts a concept on `(tenant, dedupe_key)` and unions the incoming aliases with the stored ones, whatever the source document's classification. The concept records only `source_entity_id`, the first document it was seen in. So a public concept's alias list can hold a confidential codename, and no column says which document contributed which alias. Counting a query word as "supported via the graph" would tell `demo-reader` that the confidential codename names something in a public fragment.

`add-graph-entitlement` (pull request #25, proposed) decides how a concept with mixed sources is shown, and `add-graph-enriched-retrieval` already brings graph context into retrieval after it. The roadmap is edited in this pull request: this item's Scope defers graph matches, and `add-graph-enriched-retrieval` gains "and adds confirmed graph matches to the coverage signal" and `Depends on: add-answerability-check`.

### D8. Off by default until the benchmark keeps it

The switch changes what agents read, and the programme keeps a change only when its benchmark row beats run-to-run noise. Off by default means merging this changes nothing for any deployment. If the row is kept, the archive pull request flips `retrieval.coverage.enabled` to `true` in `opencg.yaml` and the code default, and updates the requirement and its "Off by default" scenario before archiving (task 7.2). If not kept, the switch stays off, and the scorecard goes to the owner (task 6.5).

**How the benchmark row names its stack.** The harness's configuration hash covers the git trees of `services/`, `packages/`, `infra/` and `opencg.yaml`, plus the rendered compose configuration (`bench/src/opencg_bench/manifest.py`), and a publishable run needs those paths clean. The `A4-coverage` row therefore runs from a measurement commit that sets `retrieval.coverage.enabled: true` and the calibrated thresholds in `opencg.yaml`, with the pipeline image rebuilt from it, since the image bakes `opencg.yaml` in (`services/pipeline/Dockerfile`). It doesn't rely on a `.env` toggle. The measurement commit differs from merged `main` only in `opencg.yaml`, and from the ledger's reference row by this change's code plus that file, so the hash names the stack through committed trees alone. Compose files are left alone: a compose `environment:` passthrough would put an operator's `.env` value into the hash, depending on how `docker compose config` resolves `.env` where the harness runs it, whereas a committed `opencg.yaml` is the same everywhere.

### D9. Best effort

Coverage is advice. If the query raises (a pool timeout, a Postgres error), the stage logs a warning, sets `error.reason` on its span, counts `level="unavailable"`, and the request returns `coverage: null` with its fragments as usual. Failing retrieval because the advice failed would turn a degraded answer into no answer.

### D10. Audit row unchanged

The audit row does not record coverage, and coverage can't be recomputed exactly from it: the row keeps the query and `final_entity_ids`, not the title and text returned, and a later ingest changes the body. Recording coverage means a new column, a migration and a schema-readiness change, for a signal that is off by default and may not be kept. The span and the counter record each level. Open question 2.

### D11. Where the code lives

- `stages/coverage.py`: the `assess` function (pure: level, term coverage and the note), and the `stage` wrapper (query, span, metric, stage latency, best effort).
- `CatalogStore.query_term_support`: the SQL in D2, placed after `live_entity_ids`, away from `lexical_search`, which the parallel retrieval changes may edit.
- `app.py`: one guarded block after assembly, and `coverage=` on the response.

## Risks / Trade-offs

- **Synonym and codename questions** read as `partial`, and the note may make the model abstain on an answerable question. → The keep rule guards entitled accuracy with a pre-set margin, so a net loss isn't kept. The note says "if the answer depends on them". Graph aliases, the real fix, follow in `add-graph-enriched-retrieval`.
- **Uncalibrated thresholds** could mark answerable questions `weak`. → Calibrate on the development slice first (task 6.2), and commit the values before the evaluation run. The defaults matter only when the switch is on.
- **Numbers and years in questions** ("in 2025") count as terms, and a document that states the figure but not the year reads as `partial`. → This is often the right signal (the supersession questions turn on dates). Calibration shows whether it costs accuracy. Dropping number tokens is a one-line change to the SQL's alias filter if it does.
- **One extra query per request** on the catalogue pool, only when the switch is on. → It reads no table: at most 200 fragments are parsed in memory. The span records its latency.
- **Merge order with the parallel retrieval changes.** → The shared-file edits are small and listed in the proposal. Coverage runs after assembly, so a rerank or supersession stage placed earlier changes only its inputs.

## Migration Plan

None. The switch defaults off. To try it, set `OPENCG__RETRIEVAL__COVERAGE__ENABLED=true` and restart the pipeline. To roll back, unset it.

## Open Questions

1. **Default after the benchmark** (D8). If `A4-coverage` is kept, should the switch default on? The conservative default taken here is off until then; the archive pull request flips it only on a kept row.
2. **Audit the coverage level?** (D10). Not in this change. `add-audit-replay` may want it; it can add a column then.
3. **Thresholds.** The defaults (0.5 and 0.5) are guesses until the development-slice calibration. The calibrated values are committed with the evaluation run's target.
4. **Graph matches** (D7). Deferred to `add-graph-enriched-retrieval`, pending `add-graph-entitlement`'s decision on mixed-source concepts.
