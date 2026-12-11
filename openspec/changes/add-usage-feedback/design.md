## Context

What exists, on `add-background-enrichment` (proposal only) over `main`:

- **The tool.** `services/mcp-server/src/tools.ts` advertises `opencg/submit_feedback` with `{correlation_id, rating: useful | partially_useful | not_useful, notes?}` and throws `NotImplementedInMvpError`. The `mcp-server` baseline requires that error until "its follow-up change ships"; this is that change.
- **The retrieval audit row.** Every `/retrieve` writes one `opencg.audit_log` row (`030_audit.sql`) with `correlation_id`, `tenant`, `principal`, `outcome`, `candidate_ids` and `final_entity_ids` (the fragments returned after entitlement and assembly). `audit_log_correlation_ix` indexes `correlation_id`. The table is append-only by trigger except for setting `legal_hold`. `RetrievalResponse` returns the `correlation_id`, so an MCP client has what it needs to rate.
- **Who reads audit rows.** `GET /audit/recent` and `GET /audit/{id}` (`audit.read`, readers and admins, tenant-scoped, not entitlement-filtered). `add-audit-search` (#51) proposes an admin-only `GET /audit/search` and names "filter audit reads by entitlement" as a separate item. Anything stored in `audit_log` is therefore readable by every reader in the tenant.
- **Ranking.** `stages/hybrid_retrieval.py` fuses dense and lexical rankings with reciprocal rank fusion and cuts to `n = min(top_k × overfetch, 200)` candidates; `stages/entitle.py` asks OPA per candidate; `stages/assemble.py` fills the token budget in score order. `add-rerank-and-compression` (#39) adds a rerank stage.
- **The runtime.** `add-background-enrichment` D8 leaves `runtime.consume(stream, group, handler)` and `runtime.every(name, interval, handler)` in `enrichment/worker.py` for this change, with Valkey locking, Postgres schedule state and `opencg_enrichment_jobs_total{job,outcome}`. It uses init `150_`.
- **The benchmark.** `add-benchmark-harness` keeps or drops every retrieval change on an A4-onward row against the reference row (its D12 and D16), with development and evaluation question sets and a leak scorer.

## Goals / Non-Goals

**Goals:** a working `submit_feedback`; feedback that can only rate what the rater was given; an append-only record; a usage score that later work can read; a ranking use that can't leak across entitlement and stays off until measured.

**Non-Goals:** implicit signals, a feedback read API or admin page, a sandbox rating control, learning-to-rank, per-principal personalisation, using notes.

## Decisions

### D1. Feedback is bound to the rater's own retrieval

`POST /feedback` looks up one `audit_log` row:

```sql
SELECT id, created_at, final_entity_ids FROM opencg.audit_log
WHERE correlation_id = $1 AND tenant = $2 AND principal = $3
  AND outcome = 'ok' AND created_at >= now() - make_interval(hours => $4)
ORDER BY created_at DESC LIMIT 1
```

- **Principal as well as tenant.** A correlation ID is a string the client can choose (`RetrievalRequest.correlation_id`) and may appear in logs. Binding to the principal means knowing someone else's ID gains nothing.
- **`final_entity_ids`, not `candidate_ids`.** Candidates include documents entitlement denied. Rating only final fragments means a rater can never attach a signal to a document they weren't shown, and the endpoint can't be used to probe whether an entity ID was a hidden candidate.
- **`entity_ids` omitted** means every final fragment; given, it must be a non-empty subset (at most 200). Duplicates are collapsed.
- **Age limit** `usage.feedback.max_age_hours` (default 168) keeps ratings close to the retrieval they describe and bounds the scan.
- **Partition scan.** `audit_log` has only its default partition today, so the correlation index serves the lookup. When `add-audit-partitions` lands, the `created_at` bound prunes partitions.

*Alternative:* trust the client's list of entity IDs. Rejected: it would let anyone rate any document, including hidden ones.

### D2. One answer for "not yours", "missing" and "too old"

All three return `404 retrieval_not_found`. A rated entity outside the row's `final_entity_ids` returns `422 entity_not_in_retrieval`, and is only reachable once the caller has proved the retrieval is theirs, so it reveals nothing about other people's retrievals. A tombstoned entity in the retrieval can still be rated; the score ignores it (D4).

### D3. An append-only log, one row per rated entity

`infra/postgres/init/160_usage_feedback.sql`:

```sql
CREATE TABLE IF NOT EXISTS opencg.usage_feedback (
  id             BIGSERIAL PRIMARY KEY,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  feedback_id    UUID NOT NULL,          -- shared by the rows of one submission
  tenant         TEXT NOT NULL,
  principal      TEXT NOT NULL,
  correlation_id TEXT NOT NULL,
  audit_id       BIGINT NOT NULL,
  audit_created_at TIMESTAMPTZ NOT NULL, -- with audit_id, the audit row's key
  entity_id      UUID NOT NULL,
  content_hash   TEXT,                   -- the entity's hash when rated
  rating         TEXT NOT NULL CHECK (rating IN ('useful','partially_useful','not_useful')),
  notes          TEXT CHECK (char_length(notes) <= 1000),
  channel        TEXT NOT NULL DEFAULT 'mcp' CHECK (channel IN ('mcp','sandbox','api'))
);
-- indexes: (tenant, entity_id, principal, created_at DESC); (tenant, created_at DESC); (correlation_id)
```

- A trigger refuses every `UPDATE` and `DELETE`, as on `audit_log` and `graph_audit_log`. Re-rating writes new rows; D4 uses each principal's latest. No foreign key to the partitioned `audit_log` (Postgres can't reference a partitioned table's composite key cheaply); `(audit_id, audit_created_at)` is enough to join.
- `content_hash` is read from `opencg.entity` at insert. A rating describes the content the rater saw; D4 counts only ratings at the entity's current hash, so an edited document starts afresh.
- `090_grants.sql` grants table privileges by schema; the new script grants `SELECT, INSERT` on `usage_feedback` and `SELECT, INSERT, UPDATE, DELETE` on `usage_score` to the application role, so the trigger is the only path that refuses changes.
- `opencg.usage_score (tenant, entity_id, score REAL, raters INT, computed_at)`, primary key `(tenant, entity_id)`, is derived state and rewritten in place, like `enrichment_job_state`.
- The schema check (`storage/schema.py`) names both tables, so `/readyz` fails on a volume without the script.

### D4. The score: latest rating per distinct rater, smoothed, with a floor on raters

The `usage_score` job, per tenant:

1. Take each `(principal, entity_id)`'s latest row within `window_days` (default 90), where `content_hash` equals the live entity's current hash.
2. Value it `useful` = 1, `partially_useful` = 0.5, `not_useful` = 0.
3. For each live (not tombstoned) entity with `n ≥ min_raters` (default 3) distinct raters: `score = (Σ values + prior × m) / (n + m)` with `prior = 0.5`, `m = 5`.
4. Replace the tenant's rows in `usage_score` in one transaction (delete, then insert).

Why this shape:

- **One vote per person per entity.** Spamming feedback moves nothing beyond one rater's latest opinion.
- **A floor on raters.** One or two people can't move a document, and a score never reflects a single identifiable person's opinion. With `m = 5`, three unanimous raters give 0.69 or 0.31 (a boost of ±7.5% at the default weight), not 1 or 0; the full ±20% needs many raters in agreement.
- **No leak from the aggregate.** Every rating counted was given by someone who was shown that entity (D1). The score is only ever used to reorder that same entity for a caller who is already entitled to it (D7), and no API returns it. A caller learns nothing about any document they can't see.

*Alternatives:* a click-through or dwell signal (no such signal exists over MCP); an exponential time decay (one more knob; a window is easier to explain; open question).

### D5. A schedule, not a stream

The worker registers `runtime.every("usage-score", interval_minutes, handler)` (default 15). It does not register a stream consumer, and the pipeline publishes nothing.

- Feedback is already durable in Postgres when `POST /feedback` returns, so a stream adds a second copy, not reliability.
- Publishing would need a Valkey client in the pipeline, which today has none.
- A full recompute per tenant is one grouped query over an indexed table: small at expected volumes (thousands of rows), and always correct, where an incremental update must handle re-ratings, content changes and the window.

If volumes grow, a `usage-signals` consumer can update scores incrementally without changing any table or spec scenario here.

### D6. `feedback.submit`, granted to readers, not state-changing

`ROUTE_ACTIONS[("POST", "/feedback")] = "feedback.submit"`, and `infra/opa/data/opencg.json` lists it for `reader` and `admin`. It doesn't end in `.read`, so the "Default action permissions" requirement is modified to name it. It is not in `STATE_CHANGING`: the feedback row already records who rated what and when, so an extra `access_audit_log` row per submission adds nothing. A deny is still logged, as for every action.

### D7. The boost runs on entitled candidates, just before assembly

With `retrieval.usage_boost.enabled: true`, a new stage `stages/usage_boost.py` runs after entitlement (and after rerank when #39 lands) and before `assemble`:

1. Read `usage_score` for the entitled candidates' IDs in one query (`tenant = $1 AND entity_id = ANY($2)`).
2. `score × (1 + weight × (2 × usage − 1))`, default `weight` 0.2; candidates without a row are unchanged.
3. Stable re-sort by the new score.

It makes no model call (no token accounting needed), records `usage_boosted` and `usage_boost_weight` on the retrieval span, and increments `opencg_retrieval_usage_boosted_total`. A read error logs, counts `outcome="error"` and leaves the order unchanged: a missing boost is not a failed retrieval.

**Why after entitlement:** before it, a hidden document's score could lift it into the overfetch cut and push an entitled document out, so a caller would see fewer or different results because of a document they can't read. After it, only entitled candidates are touched, so the caller's result depends only on documents they can see.

*Alternative:* boost in the fusion stage, where the score is formed. Rejected for the reason above.

### D8. Configuration

```yaml
usage:
  feedback:
    max_age_hours: 168
  score:
    interval_minutes: 15
    window_days: 90
    min_raters: 3
retrieval:
  usage_boost:
    enabled: false     # a retrieval change: off until the benchmark row is kept (D9)
    weight: 0.2
```

`usage.score` runs whenever the enrichment worker runs, so scores exist before anyone turns the boost on.

### D9. The benchmark row: `usage-boost`

The boost changes ranking, so it is a retrieval change under the Now band's rule. It is an A4-onward row, compared with the ledger's reference row under `add-benchmark-harness` D12 and D16, and the default stays `false` unless the row is kept.

- **Stack.** A freshly reset demo stack (feedback is append-only, so a row can't be cleaned up in place), with the reference row's configuration plus `usage_boost.enabled: true`.
- **Seeding, development set only.** For each development question, every benchmark persona entitled to its answer document asks it through `retrieve_for_context` and then calls `submit_feedback`: `useful` for fragments from the answer document, `not_useful` for the rest; unanswerable questions rate nothing. These are simulated, perfectly accurate raters, so the row measures the best case. Then the `usage_score` job runs once.
- **Scoring, evaluation set only**, as every other row: answer accuracy (the target metric), calculations, leaks, abstention, tokens per correct answer.
- **Reported with it:** how many evaluation questions' answer documents have a score (coverage), and how many evaluation answer documents were also development answer documents (the overlap through which the boost can help). With no overlap, the boost can't help, and the row is reported as not measurable rather than as a loss.
- **Keep rule:** the harness's rule, and zero increase in leaks. A kept row flips the default in a follow-up pull request with the ledger entry; until then, operators can turn it on at their own risk.
- **Sensitivity (description only):** a second seeding with 20% of ratings flipped, to show how much noisy raters cost.

`bench/` gains `seed_feedback.py` and the row's entry in `bench/config.yaml`; the row runs once this change and the harness have both merged.

## Risks / Trade-offs

- **Popularity loop.** Boosted fragments get rated more. The weight cap (±20%) and the window limit it; the row would show harm as an accuracy drop.
- **Coordinated raters.** Three colluding principals can move a document by at most 20% for their whole tenant. Each rater must have been shown the document, and every rating is logged with its principal.
- **Notes are free text** and may hold sensitive content. They are stored, bounded and never returned or sent to a model; the log is append-only, so they can't be erased (Open questions, 2).
- **`none` auth mode** has one stub principal, so every rating is one rater and no score passes `min_raters`. That is correct: dev stacks without identities produce no shared signal.
- **Simulated raters overstate the benefit.** The row says so; the sensitivity seeding shows the gap.

## Migration Plan

1. Apply `160_usage_feedback.sql` with `make db-apply SQL=160_usage_feedback.sql`; new volumes get it from init. Idempotent (`IF NOT EXISTS`, `CREATE OR REPLACE` trigger function).
2. Deploy the pipeline, MCP server and worker. `submit_feedback` starts recording; scores start appearing once entities pass `min_raters`; ranking is unchanged.
3. Rollback: revert the services. Feedback rows stay; nothing else reads them. The boost is off unless someone turned it on.

## Open Questions

1. **Implicit signals.** Should appearances in `audit_log.final_entity_ids` feed the score? Default: no; they measure retrieval, not usefulness.
2. **Retention of feedback rows and notes.** Append-only means no erasure. Default: follow whatever `add-audit-partitions` decides for audit retention; until then rows are kept.
3. **A read API.** An admin-only `GET /feedback/search` following `add-audit-search`'s pattern (own action, tenant-scoped, notes included only for admins)? Default: none in this change.
4. **`min_raters` and the benchmark.** If too few personas can see each answer document to reach 3, should the row run with a lower floor? Default: no; report coverage and keep the shipping configuration.
5. **Sandbox channel.** `add-answer-sandbox` would rate an answer, not fragments. Default: it rates the fragments the answer cited, with `channel: "sandbox"`.
