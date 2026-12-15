Roadmap item: [`add-usage-feedback`](../../../ROADMAP.md#add-usage-feedback)

## Why

Roadmap item `add-usage-feedback` (Next band, size M; from `add-foundation` 2.2, 4.6 and 11.5). It depends on `add-background-enrichment`, whose job runtime this change registers a schedule on.

`opencg/submit_feedback` is advertised in every `tools/list`, with a `correlation_id` and a `rating`, but it answers `not_implemented_in_mvp`. Nothing records whether a retrieval helped, so openCG can't learn which fragments its users find useful, and an operator can't see which documents keep disappointing people.

Feedback is also a way to leak. A rating names documents, and a ranking signal built from many people's ratings is shared state. This change records feedback only for fragments the rater was actually given, and uses the aggregate only to reorder fragments the caller is already entitled to, so a hidden document can't influence, or be inferred from, anything another caller sees.

The item is in Next, not Now. It runs now because its dependency is proposed and because it builds the store and the signal without changing ranking: the ranking use is a retrieval change, so it ships **off** and is measured as its own benchmark row (design D9) under the Now band's keep rule before anyone turns it on.

## What Changes

- **`opencg/submit_feedback` works.** It takes `correlation_id`, `rating` (`useful`, `partially_useful`, `not_useful`), optional `notes` (up to 1,000 characters) and an optional new `entity_ids` (the fragments being rated; default: every fragment that retrieval returned). The MCP server forwards it with the caller's identity to a new pipeline route, `POST /feedback`, and returns `{feedback_id, rated_entity_ids}`. `search` and `get_entity` stay `not_implemented_in_mvp`.
- **Feedback is bound to what the rater was given.** The pipeline looks up the retrieval audit row with that `correlation_id`, the caller's tenant **and** the caller's principal, an `ok` outcome, and an age under `usage.feedback.max_age_hours` (default 168). Every rated entity must be in that row's `final_entity_ids`. A correlation ID that is missing, belongs to someone else or is too old gets the same `404 retrieval_not_found`; an entity outside the retrieval gets `422 entity_not_in_retrieval`. No candidate that entitlement dropped can be rated.
- **An append-only feedback log.** New init script `infra/postgres/init/160_usage_feedback.sql` creates `opencg.usage_feedback`: one row per rated entity (tenant, principal, correlation ID, the audit row's ID and time, entity ID, rating, notes, `channel`, a shared `feedback_id`). A trigger refuses `UPDATE` and `DELETE`, like the other audit logs. A changed opinion is a new row; the aggregate uses each principal's latest rating per entity.
- **A usage score, computed in the background.** A `usage-score` schedule on the enrichment worker (`runtime.every`, default every 15 minutes) recomputes `opencg.usage_score (tenant, entity_id)`: a smoothed mean of the latest rating of each distinct rater in the last `window_days` (default 90), between 0 and 1 with 0.5 as neutral, and the rater count. An entity with fewer than `min_raters` (default 3) distinct raters, or tombstoned, gets no row. This table is derived state and is rewritten in place.
- **A ranking boost, off by default.** With `retrieval.usage_boost.enabled: true`, retrieval multiplies the score of each **entitled** candidate by `1 + weight × (2 × usage − 1)` (default `weight: 0.2`, so 0.8× to 1.2×) after entitlement and any rerank, and before compression and assembly, then re-sorts. Candidates the caller can't see are never read, boosted or counted. The retrieval span records `usage_boosted` (how many candidates had a score). Default `false` until the benchmark row in design D9 is kept.
- **Authorization.** A new action, `feedback.submit`, granted by default to `reader` and `admin`, maps `POST /feedback`. It is not state-changing in the guard's sense: the feedback row is its own record of who did what.
- **Nothing reads feedback back over the API.** Neither MCP nor any pipeline route returns ratings, notes or usage scores. Feedback is not in `opencg.audit_log`, so `GET /audit/*` and `add-audit-search`'s `GET /audit/search` don't expose it. A read route is an open question.
- **Metrics:** two new families in `opencg_shared.metrics`: `opencg_feedback_total{rating,outcome}` (one per submission) and `opencg_retrieval_usage_boosted_total{outcome}` (`boosted`/`unscored` per candidate, `error` per failed read). A failed `usage-score` run is recorded by the base runtime in `enrichment_schedule`; the MCP server's existing tool counter covers `submit_feedback`.
- **Benchmark row.** `bench/` gains a feedback-seeding step and an A4-onward row, `usage-boost`, defined in design D9. Running it and recording the ledger entry belong to the follow-up that would flip the default, after the harness merges.
- **Docs:** `docs/MCP.md` (the tool), `docs/API.md` (`POST /feedback`), `docs/OPERATIONS.md` (settings, `make db-apply SQL=160_usage_feedback.sql`, why the boost is off), `docs/ARCHITECTURE.md` (the feedback flow), CHANGELOG.

### Not in this change

- Implicit signals (how often an entity is retrieved or cited). The audit log already holds appearances; using them is an open question.
- A thumbs-up in the answer sandbox (`add-answer-sandbox`, PR #29). It can call `POST /feedback` with `channel: "sandbox"` against its own retrieval's correlation ID; this change reserves the channel value and builds no UI.
- An admin page or read API for feedback, and using notes for anything.
- A Valkey stream for feedback (design D5).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `mcp-server`: `submit_feedback` becomes functional; the tool surface requirement changes.
- `catalog-store`: the append-only `usage_feedback` log and the derived `usage_score` table, and their init script.
- `retrieval-pipeline`: `POST /feedback`, the `feedback.submit` action and its default grant, and the optional usage boost after entitlement.
- `background-enrichment` (added by `add-background-enrichment`): the `usage-score` schedule.

The roadmap item lists `mcp-server` and `catalog-store`; this pull request adds `retrieval-pipeline` and `background-enrichment` to it, because the route, the action and the boost live in the pipeline and the score is a worker schedule.

## Impact

- **Code:**
  - `services/mcp-server/src/tools.ts` (the tool, its schema and description), `pipeline-client.ts` (`submitFeedback`), and tests.
  - `services/pipeline/src/opencg_pipeline/`: `app.py` (`POST /feedback`), new `storage/feedback.py` (validation lookup, inserts, score reads), new `stages/usage_boost.py`, `security.py` (`ROUTE_ACTIONS`), `storage/schema.py`.
  - `services/ingestion/src/opencg_ingestion/enrichment/usage_score.py` and its registration in `enrichment/worker.py`.
  - `packages/shared-py`: `types.py` (`FeedbackRequest`, `FeedbackResponse`), `config.py` (`UsageCfg`, `retrieval.usage_boost`), `metrics.py` (two families); `packages/shared` mirrors the wire types.
- **Infra:** `infra/postgres/init/160_usage_feedback.sql`; `infra/opa/data/opencg.json` (`feedback.submit`) and a policy test; `opencg.yaml`.
- **Existing volumes** need `make db-apply SQL=160_usage_feedback.sql`.
- **Benchmark:** `bench/` (seeding step, row config). The live run and ledger entry are in the follow-up that flips the default.
- **Follow-up on the base branch:** `add-background-enrichment` D8 says this change adds a `usage-signals` consumer; it adds only the schedule (design D5), so that sentence needs updating there.
- **Overlap with open PRs:**
  - `add-background-enrichment` (base, proposal only) provides `runtime.every` and takes init 150; this change uses 160.
  - `add-audit-search` (#51) and `redesign-admin-data-pages` (#36) read `opencg.audit_log`; this change only reads it by `correlation_id` through the existing index and adds no column. Both modify "API action authorization"; whichever lands later merges the action list.
  - `add-rerank-and-compression` (#39) adds a rerank stage. The boost runs after entitlement and rerank, before compress and assemble, so it changes which fragments fit the budget (design D7).
  - `add-answer-sandbox` (#29) can add a rating control later on this route.
