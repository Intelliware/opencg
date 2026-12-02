## Context

`tests/smoke/run.sh` builds a local Git repository from `tests/smoke/fixtures/knowledge-repo/` at `/tmp/opencg-smoke-<id>` in the ingestion container, ingests it, and asserts on the `git://opencg-smoke-<id>/` prefix. We call each such copy a **fixture prefix**. A smoke run in `oidc` mode owns two (`<run-id>` and `<run-id>-legal`); an e2e run owns two (`e2e-<stamp>-<pid>` and its `-ui` copy). The run ID is stamped into the README (`Smoke run: <id>`) so the chat stub can name run-unique concepts, but the rest of the text, including the line every query targets, is identical across copies. On exit the runner deletes the directory; the catalogue rows, Qdrant points, concepts and edges stay.

Scoping assertions by prefix keeps mutations safe (the `Current-run assertions` requirement) but not reads. These lookups rank or page across every copy:

| Lookup | Window | Why older copies crowd it |
|---|---|---|
| `/retrieve` and MCP `retrieve_for_context`, dense leg | Qdrant top `2 × top_k` (20), then tombstoned points dropped | Tombstoning never touches Qdrant (`catalog.live_entity_ids`), and older chunks are near-identical vectors |
| `/search/vector` (smoke and e2e) | Qdrant top `2 × top_k` (40), then tombstoned points dropped | Same |
| `/retrieve`, lexical leg | `top_k` (10) from Postgres full-text search with `plainto_tsquery('simple', …)` | Every live copy contains every query word |
| e2e `/graph/edges?state=candidate&limit=200` and `/entities?source=git&limit=200` | First 200 | The review queue is ordered by `confidence DESC, created_at DESC` (`graph.py:216`). Smoke's own lookup is safe, because its 0.99 edge is the newest at the top confidence; e2e's 0.9 `derived_from` edge (`graph.spec.ts:50-53`) falls behind every older 0.99 candidate left by runs that failed before promoting, and behind older 0.9 candidates |

### How the graph is keyed

Two extractors write concepts, and they behave differently on repeat ingests:

- **Graphifyy (code):** concepts are keyed by `(tenant, dedupe_key)` of the symbol or file name (`graph_writer.py:126-162`), so `context_tools.py`, `select_context()` and `assemble_context()` are **one shared set** across every copy. On conflict the writer updates the symbol fields but never the `state`, so a tombstoned concept stays tombstoned in Postgres while AGE marks it confirmed, and its edges are re-confirmed between tombstoned concepts (`graph_writer.py:221-225`). These concepts don't accumulate, so there is nothing to prune.
- **Text extraction with the chat stub:** the stub names the two concepts `Smoke catalogue <id>` and `Context windows <id>` (`tests/smoke/chat_stub/server.py:15-19`) and links them with a 0.99 `related_to` and a 0.9 `derived_from` candidate. These are **unique to their fixture prefix** and are what accumulates in the review queue.
- **Text extraction in cloud mode (`make smoke-cloud`):** concept names come from the real model and may coincide with other data. Pruning them has the same un-tombstone problem (`text_graph_writer.py:80-89`), so they are left alone. Cloud mode is a bounded, rare canary (two chunks a run) and doesn't assert on the review queue.

### Smoke and e2e can't run at the same time

`make e2e` applies `docker-compose.e2e.yml`; `make smoke` brings up `ingestion` without it (`run.sh:220`), which recreates the container and wipes `/tmp`. Smoke also kills every in-container `opencg_ingestion.cli git` process on exit (`run.sh:80-89`), and e2e's teardown stops `smoke-chat` and recreates ingestion (`global-setup.ts:84`). They already interfere, so this change does not claim to make them concurrent.

## Goals / Non-Goals

**Goals:**

- `make smoke` and `make e2e` pass on a stack that has run them many times before, as reliably as on a fresh one.
- Current-run smoke assertions find current-run content because the query is unique to the copy, not because there is nothing else in the stack.
- Leftover smoke data stops growing: each run removes what earlier runs left.

**Non-Goals:**

- Changing product behaviour: making tombstones remove Qdrant points, adding a bulk tombstone API, or making the graph writers un-tombstone a concept they re-confirm. Those are product changes for a retrieval or knowledge-graph roadmap item.
- Running smoke and e2e side by side.
- The demo packs and corpus, which use fixed source URIs per folder and have `make demo-reset`.
- Hard-deleting catalogue rows. Audit logs reference entity IDs, and the project's delete is a tombstone.
- Changing the e2e specs' queries. They already contain the run ID, and the prune removes the copies that crowd them.

## Decisions

### D1. A single-word token in every chunk and every current-run smoke query

`fixture_token ID` prints `smk` followed by the ID's lowercase letters and digits: `20261202101500-4242` gives `smk202612021015004242`, and its legal copy `20261202101500-4242-legal` gives `smk202612021015004242legal`. `fixture_create` replaces a `SMOKE_RUN_TOKEN` placeholder in:

- every paragraph of the README;
- the docstring of each function in `context_tools.py`. Code is chunked per symbol by `chunk_code_by_symbols` (`chunking.py:187-238`), which drops the module node and any lines before the first symbol, so a module docstring would reach no chunk;
- the line `fixture_add_phrase` appends to the legal copy, which carries the legal copy's token.

`LEGAL_PHRASE` is replaced by the legal copy's token, so there is one run-unique word per copy. Every smoke query that asserts on current-run content appends the token of the copy it targets: `amber-context protocol <token>` for the main copy (`/retrieve`, `/search/vector`, the post-tombstone check, the MCP call and the `smoke-obs` traced call), and `<legal token> privileged legal matter settlement terms` for the legal copy's `/retrieve` and `/search/vector` checks.

With the token in the query, `plainto_tsquery` requires it, so only the targeted copy matches the lexical leg's full-text condition. The token also moves the query vector towards that copy's chunks, though the dense leg alone can't be relied on; D2 clears the dense window.

A unit test stamps the fixture the way `fixture_create` does and runs the ingestion chunkers over it: fewer than 20 chunks, at least one with symbol metadata, and every chunk containing the token.

**Why a token, not the ID itself:** IDs contain hyphens, which the `simple` text-search configuration (and the English one `improve-retrieval-basics` proposes) splits into number words that other copies share in part.

### D2. Prune earlier fixture prefixes at the start of a run

`fixture_prune [KEEP_ID…]`, run as a stage in `run.sh` after the Qdrant version check and before `fixture_create`, and by the e2e global setup before its `create`:

1. **Read the effective settings.** Tenant and Qdrant collection prefix come from the running pipeline's own configuration (`load_config()` inside the pipeline container), so `opencg.yaml` and environment overrides both count. All SQL is scoped to that tenant, as the pipeline's delete routes are (`catalog.py:213`, `graph.py:357,478`).
2. **Select prefixes to prune.** A fixture prefix under `git://opencg-smoke-` is a candidate when it is not in `KEEP_ID…` and it still has work: at least one live entity, or at least one non-tombstoned stub concept (D3). It is pruned when its directory is missing from the ingestion container, or when `max(updated_at)` over its entities is older than `SMOKE_PRUNE_MAX_AGE_SECONDS` (default 7200). Fully pruned prefixes are never selected again, so the cost of a run doesn't grow with history.
3. **Graph.** Tombstone, through `DELETE /graph/edges/{id}`, every non-tombstoned edge with an endpoint among the selected prefixes' stub concepts; then those concepts, through `DELETE /graph/concepts/{id}`. The reason is `smoke: prune earlier runs`.
4. **Qdrant.** If the `<prefix>git` collection is missing (404), there are no points. Otherwise, for the selected prefixes' chunk entities (`parent_entity_id IS NOT NULL`; parent rows are never upserted to Qdrant, `pipeline_runner.py:125-210`), live or tombstoned, ask which points exist (`POST /collections/{name}/points` with `with_payload` and `with_vector` false), then delete only those with `POST /collections/{name}/points/delete?wait=true`, in batches of 500. The count reported is the number of existing points deleted.
5. **Entities.** Tombstone the selected prefixes' live entities through `DELETE /entities/{id}`. This is last, so a prune stopped part-way still has live entities and is selected again next time.
6. **Directories.** `fixture_remove` each selected prefix whose directory still exists (the age-pruned case).
7. **Report** prefixes, entities, concepts, edges and points pruned.

The per-ID calls run in one Python helper (`tests/smoke/prune.py`, standard library only) that keeps one HTTP connection open per service and sets a timeout on every request; `lib.sh` passes it a fresh bearer-token header file for each batch of 200 calls. That replaces about 17 `curl` processes per pruned smoke prefix in `oidc` mode with a few requests over a reused connection. In `oidc` mode the calls run as the `opencg-smoke` service account (which has the admin role) and are audited; in `none` mode, as the local user. SQL is used only to select IDs, as the smoke and `make demo-reset` already do.

**Why tombstone through the API rather than update rows in SQL:** the API writes the access and graph audit rows; a SQL update would be the one unaudited state change in the test suite.

**Why delete Qdrant points directly:** the product never removes points on tombstone, so without this the dense window keeps filling with tombstoned smoke chunks. The points belong to fixture chunks tombstoned in the same stage.

**Alternatives considered:**
- *Token only, no prune.* Fixes the lexical leg, but not the dense window or e2e's review queue, and the stack keeps growing. Rejected.
- *Prune at the end of each run.* A run that is killed, times out or fails leaves its data, which is how stacks accumulate it. The roadmap item asks for cleanup at the start.
- *A separate Qdrant collection or tenant for smoke.* Would need per-run configuration and would no longer test the default path. Rejected.

### D3. Prune only what is unique to a fixture prefix

The graph step touches only the chat stub's concepts, `Smoke catalogue <id>` and `Context windows <id>`, matched by exact name for each selected prefix's ID, and the edges that end at them. Their names contain the prefix's ID, so no later ingest re-creates them and the graph writers' missing un-tombstone (Context) can't bite. Graphifyy concepts and edges are shared across every copy and don't accumulate; cloud-mode concepts may be shared with other data. Neither is pruned.

Because a stub edge's endpoints are unique to one prefix, the edge belongs to that prefix whatever its evidence rows say. Evidence rows survive tombstoning (catalog-store spec), so an evidence-based rule would have to reason about earlier prunes; the name rule doesn't.

### D4. A prefix is kept while its directory exists, up to a maximum age

Each run deletes its directories in its exit trap, so a present directory means its run may still be going, typically a hand-run `fixture.sh create` + `ingest` being debugged in the same container. The maximum age catches directories a killed run left behind; the age is `max(updated_at)` over the prefix's entities. Recreating the ingestion container wipes `/tmp`, so after a recreate every earlier prefix counts as finished; that is why smoke and e2e must not overlap (Context).

### D5. Its own deadline, resumable

The prune runs under `run_timed` with `SMOKE_PRUNE_TIMEOUT_SECONDS` (default 120). `run_timed` gains two things all stages benefit from: the stage deadline is capped at the overall budget left, and a stage can pass a hint printed on failure. The prune's hint is `tests/smoke/fixture.sh prune`, which has no deadline. Every request in the helper and every `curl` in `fixture_prune` has a timeout, so a hung call can't outlive the stage. Each step skips what is already done, so a stage that times out on a large backlog has still made progress.

### D6. Shared with e2e through `fixture.sh`

`PIPELINE_URL`, `QDRANT_URL` and `psql_value` move from `run.sh` to `lib.sh`. `fixture.sh prune [KEEP_ID…]` runs `auth_init`, sets `trap auth_cleanup EXIT`, and calls `fixture_prune`. The e2e global setup calls it before `create`. In CI, where `make smoke` runs first, the e2e prune removes the smoke run's leftovers, and the next smoke removes e2e's.

### Measurement

This change is not a benchmark row. It is kept if:

1. **Reproduce first.** On a local stack with at least 30 leftover smoke runs (repeated `make smoke`), five more `make smoke` runs and one `make e2e` show at least one crowding failure at a current-run lookup. If none does, stop and report to the owner before implementing D2.
2. **After the change, on that stack,** the first `make smoke` prunes the backlog within its deadline (or after one `fixture.sh prune`) and passes. Then 10 consecutive `make smoke` runs pass, each pruning exactly the previous run's prefixes (two in `oidc` mode, one in `none` mode), and `make e2e` passes after them.
3. `make smoke && make e2e` pass in CI.

## Risks / Trade-offs

- **The prune deletes data a developer wanted** → it touches only `git://opencg-smoke-` entities and the stub's run-named concepts, in the configured tenant, and prints counts.
- **A slow first run on a very old stack** → D5: capped and resumable; `fixture.sh prune` clears a backlog once without a deadline.
- **Old graphifyy, cloud and pre-change state is left** → shared graphifyy concepts don't grow; cloud-mode candidates grow by at most a few per `make smoke-cloud`. Not worth the un-tombstone risk.
- **Audit tables grow with prune rows** → about 20 rows per pruned prefix, alongside the retrieval audit rows each run already writes. The tables are append-only by design.
- **Direct Qdrant deletes drift from what the product does** → only for fixture chunks tombstoned in the same stage. If tombstones later remove points, step 4 deletes nothing and can be dropped.
- **A recreated ingestion container prunes a run in progress** → only when smoke and e2e overlap, which already breaks both (Context). The docs say not to overlap them.

## Open Questions

1. Is a direct Qdrant point delete from the test harness acceptable, or do you want tombstones to remove Qdrant points in the product (a retrieval change outside this item)?
2. Is two hours the right maximum age for a prefix whose directory survived, or should the directory be the only signal?
3. Should there be a `make smoke-prune` target, or is `tests/smoke/fixture.sh prune` enough?
4. The graph writers re-confirm a tombstoned concept in AGE but not in Postgres (`graph_writer.py:126-162`). This change avoids that path, but it is a product bug for any re-ingest after a reviewer tombstones a code concept. Should it become its own roadmap item?
