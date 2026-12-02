## Context

`tests/smoke/run.sh` builds a local Git repository from `tests/smoke/fixtures/knowledge-repo/` at `/tmp/opencg-smoke-<run-id>` in the ingestion container, ingests it, and asserts on that run's `git://opencg-smoke-<run-id>/` prefix. The run ID is stamped into the README (`Smoke run: <run-id>`) so the chat stub can name run-unique concepts, but the rest of the text, including the line every query targets, is identical across runs. On exit the runner deletes the directory; the catalogue rows, Qdrant points, concepts and edges stay, by design, so that "every assertion is scoped to the run's source_uri prefix" (`lib.sh`).

Scoping assertions by prefix keeps mutations safe (the `Current-run assertions` requirement) but not reads. Three lookups rank or page across every run:

| Lookup | Window | Why older runs crowd it |
|---|---|---|
| `/retrieve` and MCP `retrieve_for_context`, dense leg | Qdrant top `2 × top_k` (20), then tombstoned points dropped | Tombstoning never touches Qdrant (`catalog.live_entity_ids`), and older chunks are near-identical vectors |
| `/search/vector` | Qdrant top `2 × top_k` (40), then tombstoned points dropped | Same |
| `/retrieve`, lexical leg | `top_k` (10) from Postgres full-text search with `plainto_tsquery('simple', …)` | Every live copy contains every query word |
| `/graph/edges?state=candidate&limit=200` | First 200 by confidence | The chat stub gives every run's edges the same confidence |

The admin UI e2e suite uses the same helpers (`tests/smoke/fixture.sh`), the same prefix (`git://opencg-smoke-e2e-…/`) and the same review-queue and `/entities?limit=200` lookups.

## Goals / Non-Goals

**Goals:**

- `make smoke` passes on a stack that has run it many times before, as reliably as on a fresh one.
- Current-run assertions find current-run content because the query is unique to the run, not because there is nothing else in the stack.
- Leftover smoke data stops growing: each run removes earlier runs' fixtures.

**Non-Goals:**

- Changing product behaviour. Making tombstones remove Qdrant points, adding a bulk tombstone API or filtering tombstones inside Qdrant are retrieval changes; if wanted, they belong to a retrieval roadmap item, measured on the benchmark.
- The demo packs and corpus. They use fixed source URIs per folder, so re-seeding updates entities in place and `make demo-reset` already tombstones them.
- Hard-deleting catalogue rows. Audit logs reference entity IDs, and the project's delete is a tombstone.

## Decisions

### D1. A single-word run token in the content and in every current-run query

`fixture_token RUN_ID` prints `smk` followed by the run ID's lowercase letters and digits (for `20261202101500-4242` it is `smk202612021015004242`; for the legal copy `20261202101500-4242-legal` it is `smk202612021015004242legal`). `fixture_create` replaces a `SMOKE_RUN_TOKEN` placeholder in two places: the README paragraph that holds `amber-context protocol`, and the module docstring of `context_tools.py`, so every chunk carries it. The smoke's current-run queries become `amber-context protocol <token>`.

With the token in the query, `plainto_tsquery` requires it, so only the current run matches the lexical leg's full-text condition and ranks above zero. The token also moves the query vector towards the current run's chunks, though the dense leg alone can't be relied on for that; D2 is what clears the dense window.

**Why a token, not the run ID itself:** the run ID has hyphens, which the `simple` text-search configuration (and the English one `improve-retrieval-basics` proposes) splits into separate number words that other runs share in part. `LEGAL_PHRASE` already uses the same digits-only trick.

**Alternative considered:** a random UUID per run. Rejected: the token must be derivable from the run ID so `fixture.sh token RUN_ID` gives e2e the same value without passing extra state.

### D2. Prune earlier runs at the start of a run, through the pipeline API, plus Qdrant points by ID

A new `fixture_prune [CURRENT_RUN_ID]` helper, run as a stage in `run.sh` after the health and Qdrant-version checks and before `fixture_create`:

1. **Find the runs to prune.** Run IDs come from distinct live or tombstoned entity source URIs under `git://opencg-smoke-`. A run is pruned when it is not the current run and either its fixture directory is missing from the ingestion container or its newest entity is older than `SMOKE_PRUNE_MAX_AGE_SECONDS` (default 7200).
2. **Graph first.** Tombstone, through `DELETE /graph/edges/{id}`, every non-tombstoned edge whose relationship evidence comes only from pruned runs' entities. Then tombstone, through `DELETE /graph/concepts/{id}`, every non-tombstoned concept whose source entity is in a pruned run and that no relationship with evidence outside the pruned runs uses (the rule `make demo-reset` uses). Both send the reason `smoke: prune earlier run <run-id>`.
3. **Entities.** Tombstone every live entity of the pruned runs through `DELETE /entities/{id}`.
4. **Qdrant.** Delete the pruned runs' entity IDs, live or already tombstoned, from the `<collection prefix>git` collection with one `POST /collections/{name}/points/delete` per batch of 500. The prefix comes from `OPENCG__QDRANT__COLLECTION_PREFIX` (default `default__`). Deleting an ID with no point is a no-op, so the step is idempotent.
5. **Report** the run, entity, concept, edge and point counts, and exit non-zero on any failed call.

The API calls go through `acurl`, so in `oidc` mode they run as the `opencg-smoke` service account (which has the admin role) and are audited, and in `none` mode as the local user. SQL is used only to select IDs, as the smoke and `make demo-reset` already do.

**Why tombstone through the API rather than update rows in SQL:** the tombstone path writes the access and graph audit rows; a SQL update would be the one unaudited state change in the test suite.

**Why delete Qdrant points directly:** the product never removes points on tombstone, so without this step the dense window keeps filling with tombstoned smoke chunks and the fix depends on the token alone. The points belong to test fixtures whose entities are tombstoned in the same stage, so no live entity loses its vector.

**Alternatives considered:**
- *Tokens only, no cleanup.* Fixes the lexical leg but not the dense window or the review queue, and the stack keeps growing. Rejected.
- *Clean up at the end of each run instead.* A run that is killed, times out or fails leaves its data, which is exactly how stacks accumulate it. The roadmap item asks for cleanup at the start; the end-of-run trap keeps only deleting the directory.
- *A separate Qdrant collection or tenant for smoke.* Would need ingestion and pipeline configuration per run and would no longer test the default path. Rejected.

### D3. A run is live while its fixture directory exists

Smoke and e2e can run against the same stack at the same time, and the smoke's legal copy and e2e's UI copy are ingested partway through a run. Each run deletes its directories in its exit trap, so a present directory means the run may still be going. The maximum age catches directories a killed run left behind; ingestion-container restarts already clear `/tmp`. The default of two hours is well above the longest smoke deadline (600 s for `smoke-obs`) and a full e2e suite.

### D4. Its own deadline, resumable

The prune stage runs under `run_timed` with `SMOKE_PRUNE_TIMEOUT_SECONDS` (default 120, capped by the remaining overall budget, like the other stages). Every step skips what is already tombstoned or deleted, so a stage that times out on a large backlog has still made progress: the failure message says to run it again, or to run `tests/smoke/fixture.sh prune` on its own, which has no deadline.

### D5. Shared with e2e through `fixture.sh`

`fixture.sh prune` and `fixture.sh token RUN_ID` expose the helpers. The e2e global setup calls `prune` before `create`, so a developer who only runs `make e2e` also stops accumulating fixtures. In CI, where `make smoke` runs first, the e2e prune removes the smoke run's leftovers before the e2e suite starts.

### Measurement

This change is not a benchmark row. It is kept if:

- on a stack seeded with at least 30 leftover smoke runs (built by running `make smoke` 30 times with the prune stage disabled, or by ingesting 30 fixture copies with `fixture.sh`), the current `make smoke` fails at least once in five runs before the change, which confirms the cause, and passes 10 consecutive runs after it;
- the first run after the change prunes the backlog within its deadline and reports the counts, and the run after that prunes exactly one run;
- `make smoke && make e2e` pass in CI and locally, with smoke and e2e each pruning the other's earlier run.

## Risks / Trade-offs

- **The prune deletes data a developer wanted** → it only touches `git://opencg-smoke-` URIs, which no product feature or demo uses; the source-URI prefix is the scope, and the stage prints counts.
- **A slow first run on a very old stack** → D4: bounded and resumable, and `fixture.sh prune` can clear the backlog once without a deadline.
- **Audit tables grow with prune rows** → about 20 rows per pruned run, against the retrieval audit rows each run already writes; the audit tables are append-only by design.
- **Direct Qdrant deletes drift from what the product does** → only for smoke points whose entities are tombstoned in the same stage. If the product later removes points on tombstone, step 4 becomes a no-op and can be dropped.
- **Concurrency edge:** a run that has created its directory but not yet ingested is invisible to the prune (no entities yet) and safe; a run whose directory was removed while its catalogue rows are still being written is not possible, because the directory is removed only on exit.

## Open Questions

1. Is a direct Qdrant point delete from the test harness acceptable, or do you want tombstones to remove Qdrant points in the product (a retrieval change outside this item's scope)?
2. Is two hours the right maximum age for a run whose directory survived, or should a run's directory be the only signal?
3. Should there be a `make smoke-prune` target, or is `tests/smoke/fixture.sh prune` enough?
