## Context

`tests/smoke/run.sh` builds a local Git repository from `tests/smoke/fixtures/knowledge-repo/` at `/tmp/opencg-smoke-<id>` in the ingestion container, ingests it, and asserts on the `git://opencg-smoke-<id>/` prefix. We call each such copy a **fixture prefix**. A smoke run in `oidc` mode owns two (`<run-id>` and `<run-id>-legal`); an e2e run owns two (`e2e-<stamp>-<pid>` and its `-ui` copy). The run ID is stamped into the README (`Smoke run: <id>`) so the chat stub can name run-unique concepts, but the rest of the text, including the line every query targets, is identical across copies. On exit the runner deletes the directory; the catalogue rows, Qdrant points, concepts and edges stay.

Scoping assertions by prefix keeps mutations safe (the `Current-run assertions` requirement) but not reads. These lookups rank or page across every copy:

| Lookup | Window | Why older copies crowd it |
|---|---|---|
| `/retrieve` dense leg (smoke `top_k` 10; MCP `retrieve_for_context` `top_k` 5, `lib.sh:339`) | Qdrant top `2 × top_k` (20, or 10 for MCP), then tombstoned points dropped | Tombstoning never touches Qdrant (`catalog.live_entity_ids`), and older chunks are near-identical vectors. The smoke's MCP check asserts only a correlation ID, so it isn't failed by crowding, but it gets the token too |
| `/search/vector` (smoke `top_k` 20; e2e `top_k` 100, `vectors.spec.ts:10`, `fixtures.ts:107`) | Qdrant top `2 × top_k` (40 for smoke, 200 for e2e), then tombstoned points dropped | Same |
| `/retrieve`, lexical leg | `top_k` (10) from Postgres full-text search with `plainto_tsquery('simple', …)` | Every live copy contains every query word |
| Review queue: smoke and e2e `/graph/edges?state=candidate&limit=200`, and the admin UI's candidate tab (`limit: 50`, `src/app/graph/page.tsx:28`) that `graph.spec.ts:62-66` clicks through | First 200 (API) or 50 (UI) | Ordered by `confidence DESC, created_at DESC` (`graph.py:216`). Each run's 0.99 `related_to` edge is the newest at the top confidence, so smoke's and e2e's promote targets are safe. e2e's 0.9 `derived_from` reject target (`graph.spec.ts:50-53`) is the newest 0.9 edge, but it sits behind every older 0.99 candidate. Those come from copies nobody promotes: every `oidc` smoke run's `-legal` copy (`run.sh:411-415`), every e2e run's `-ui` copy (`ingestion.spec.ts:20-32`) and runs that failed before promoting. So the UI tab loses it after about 49 such candidates, and the API after about 199 |

`/entities?source=git&limit=200`, which e2e also reads, is not crowded: it is ordered by `updated_at DESC` (`catalog.py:118-137`), so the newest run leads it, and it lists tombstoned rows anyway.

### How the graph is keyed

Two extractors write concepts, and they behave differently on repeat ingests:

- **Graphifyy (code):** concepts are keyed by `(tenant, dedupe_key)` of the symbol or file name (`graph_writer.py:126-162`), so `context_tools.py`, `select_context()` and `assemble_context()` are **one shared set** across every copy. On conflict the writer updates the symbol fields but never the `state`, so a tombstoned concept stays tombstoned in Postgres while AGE marks it confirmed, and its edges are re-confirmed between tombstoned concepts (`graph_writer.py:221-225`). These concepts don't accumulate, so there is nothing to prune. Their `source_entity_id` stays the file that first saw them (`040_graph.sql:66`; not updated on conflict, `graph_writer.py:137-141`). So on later runs the smoke's code-graph count (`run.sh:586-598`) reaches its minimum of two concepts through the two stub concepts, whose `source_entity_id` is the current run's README chunk (`text_graph_writer.py`, chunk URIs `<prefix>README.md#chunk=<n>` from `pipeline_runner.py`), and its edge count through the current file's Graphifyy evidence rows. This change leaves that assertion as it is.
- **Text extraction with the chat stub:** the stub names the two concepts `Smoke catalogue <id>` and `Context windows <id>` (`tests/smoke/chat_stub/server.py:15-19`) and links them with a 0.99 `related_to` and a 0.9 `derived_from` candidate. These are **unique to their fixture prefix** and are what accumulates in the review queue.
- **Text extraction in cloud mode (`make smoke-cloud`):** concept names come from the real model, aren't unique to a run, and may coincide with other data, so they are left alone. (The text writer itself keeps the stored state on conflict and reflects that state into the graph store, `text_graph_writer.py:80-110`, so the code writer's problem above doesn't apply to it.) Cloud mode is a bounded, rare canary (two chunks a run) and doesn't assert on the review queue.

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

`fixture_token ID` folds ASCII uppercase to lowercase, drops every character that is not a letter or digit, prefixes `smk` and appends the first 10 hex digits of the raw ID's SHA-256. IDs may contain `[A-Za-z0-9_-]` (`fixture.sh:56`), so folding alone would give `AB`, `A-B`, `a_b` and `ab` one token; the hash keeps them apart (review of the pull request). `20261202101500-4242` gives `smk202612021015004242` followed by its 10 hex digits. `fixture_create` replaces a `SMOKE_RUN_TOKEN` placeholder in:

- every paragraph of the README;
- the docstring of each function in `context_tools.py`. Code is chunked per symbol by `chunk_code_by_symbols` (`chunking.py:187-238`), which drops the module node and any lines before the first symbol, so a module docstring would reach no chunk;
The legal copy also gets the line `fixture_add_phrase` appends after `fixture_create` (`run.sh:412-413`); that line now carries the legal copy's token directly, in place of `LEGAL_PHRASE`, so there is one run-unique word per copy.

Every smoke query that asserts on a copy's content uses the token of the copy it targets, where the ID-derived phrase is today: `amber-context protocol <token>` for the main copy (`/retrieve`, `/search/vector` and the post-tombstone check), and the legal copy's token in place of `$LEGAL_PHRASE` in its `/retrieve` query (`<legal token> privileged legal matter settlement terms`, `run.sh:437`) and its two `/search/vector` queries (`<legal token> privileged legal matter`, `run.sh:462,480`). The MCP call and the `smoke-obs` traced call get the main token too, though they assert only a correlation ID.

With the token in the query, `plainto_tsquery` requires it, so only the targeted copy matches the lexical leg's full-text condition. The token also moves the query vector towards that copy's chunks, though the dense leg alone can't be relied on; D2 clears the dense window.

A unit test stamps the fixture the way `fixture_create` does and runs the ingestion chunkers over it: fewer than 20 chunks, at least one with symbol metadata, and every chunk containing the token as a whole word. Matching is whole-word (`\b<token>\b`), so no copy's token can match inside a longer one.

**Why a token, not the ID itself:** IDs contain hyphens, which the `simple` text-search configuration (and the English one `improve-retrieval-basics` proposes) splits into number words that other copies share in part.

### D2. Prune earlier fixture prefixes at the start of a run

`fixture_prune [KEEP_ID…]`, run as a stage in `run.sh` after the Qdrant version check and before `fixture_create`, and by the e2e global setup before its `create`:

1. **Read the effective settings from the running pipeline.** One `docker compose exec -T pipeline` call prints the tenant, the Qdrant collection prefix and the Qdrant URL from `load_config()` (so `opencg.yaml` and environment overrides both count), and the auth mode from the container's `OPENCG__AUTH__MODE`, defaulting to `none`, exactly as the pipeline reads it at startup (`settings_from_env`, `auth.py:156`, called at `app.py:57`; `load_config()` has no auth field). The prune fetches and sends bearer tokens only when that mode is `oidc`. `OPENCG_TEST_AUTH_MODE` is not used here: it defaults to `oidc` (`lib.sh:35`), but a stack after `make up-d`, after `make e2e`'s restore (`fixture.sh:36-42`) or after `OPENCG_TEST_AUTH_MODE=none make smoke` runs in `none` mode with Keycloak stopped. All SQL is scoped to the tenant, as the pipeline's delete routes are (`catalog.py:213`, `graph.py:357,478`). The Qdrant step runs `prune.py` inside the pipeline container, so it reaches the Qdrant the pipeline uses, and reads the URL as `qdrant-client` does: `host:port` with no scheme is http, a missing port is 6333 (for https too) and a path is ignored. Each run tags that helper with its own tag (shell PID and a random number), so stopping one prune stops only its own helper.
2. **Select prefixes to prune.** A fixture prefix under `git://opencg-smoke-` is a candidate when it is not in `KEEP_ID…` and it still has work: at least one live entity, at least one non-tombstoned stub concept (D3), or at least one non-tombstoned edge with either endpoint at one of its stub concepts. Tombstoning a concept doesn't cascade to its edges (`graph.py:346-399`), and the candidate list doesn't check endpoint state (`graph.py:194`), so a left-over edge is work. A candidate is pruned when its directory is missing from the ingestion container, or when `max(updated_at)` over its entities is older than `SMOKE_PRUNE_MAX_AGE_SECONDS` (default 7200). The directory listing comes from one `docker compose exec -T ingestion` call; if that call fails, the prune fails instead of treating every directory as missing. Fully pruned prefixes are never selected again, so the cost of a run doesn't grow with history. Only what a prefix provably owns counts, as D7 defines.
3. **Prune the selected prefixes in rounds of up to 25.** Each round first selects its prefixes again (the query, then the directory listing), so a prefix whose run recreated its directory during an earlier round is left alone. Then each step runs for the whole round before the next, so every prefix goes through the steps in this order:
   1. **Qdrant:** if the `<prefix>git` collection is missing (404), there are no points. Otherwise take the prefix's owned chunk entities (`parent_entity_id IS NOT NULL`; parent rows are never upserted to Qdrant, `pipeline_runner.py:125-210`), live or tombstoned, with their catalogue text, ask which points exist (`POST /collections/{name}/points` with the `text` and `tenant` payload), and delete those whose payload still holds that text and the tenant, with `POST /collections/{name}/points/delete?wait=true` and a filter on point ID, `text` and `tenant` (D7). Lookups go in batches of 500 IDs. The count reported is the number of points deleted;
   2. **Edges:** tombstone, through `DELETE /graph/edges/{id}`, every non-tombstoned edge the prefix owns at one of its stub concepts;
   3. **Concepts:** tombstone the stub concepts it owns through `DELETE /graph/concepts/{id}`. Both use the reason `smoke: prune earlier runs`;
   4. **Directory, for an age-pruned prefix:** remove it in the ingestion container (`rm -rf`, not the best-effort `fixture_remove`). If the removal fails, the prune stops here, before any entity of the round is tombstoned;
   5. **Entities, last:** tombstone the prefix's live owned entities through `DELETE /entities/{id}`, each checked against the `updated_at` it was selected with (D7).

   Each step leaves the prefix selectable until the last one is done: points go first, while the prefix's graph objects and entities still make it work, so a failed delete is retried by the next prune instead of leaving points behind a prefix that is no longer selected. So a prune stopped anywhere is picked up again, and no vector is left behind for an entity that has already been tombstoned.

   The directory goes before the entities, not after, for the same reason. Once a prefix's entities are tombstoned it has no work left and is never selected again, so a directory still waiting to be removed at that point would leak if the stage stopped. Removed first, a missing directory still marks the prefix finished, and the next prune completes it.

   **Why rounds:** each step is one SQL query and one or more `prune.py` runs, and starting either costs far more than a call. Pruning one prefix at a time would start about five processes per prefix, which is too slow for a first prune of hundreds of copies. Doing all selected prefixes in one round would leave the whole backlog half-done if the stage stopped part-way. Rounds of 25 sit between the two: the first prune of 132 copies on the development stack took 8 seconds. Within a tombstone step, the step's query selects at most 200 IDs, `prune.py` sends them (with a fresh token in `oidc` mode), and the query runs again until it selects nothing, so every batch is checked right before it is sent (D7).
4. **Report** prefixes, entities, concepts, edges and points pruned.

The per-ID calls run in one Python helper (`tests/smoke/prune.py`, standard library only) that keeps one HTTP connection open per service and sets a timeout on every request. Servers close idle keep-alive sockets (uvicorn after 5 s), so on `RemoteDisconnected`, `ConnectionResetError` or `BrokenPipeError` (writing a request body onto a socket the server has closed) the helper reconnects and retries that request once; every call is idempotent, so a retry is safe. In `oidc` mode, `lib.sh` passes it a fresh bearer-token header file for each batch of 200 calls. That replaces about 17 `curl` processes per pruned smoke run (two prefixes in `oidc` mode, about 8 or 9 calls each) with a few requests over reused connections. In `oidc` mode the calls run as the `opencg-smoke` service account (which has the admin role) and are audited; in `none` mode, as the local user. SQL is used only to select IDs, as the smoke and `make demo-reset` already do.

A unit test, `scripts/tests/test_smoke_prune.py` (run by `make test-scripts`, which `make test` includes), runs `prune.py` against a local `ThreadingHTTPServer` stub. It covers a Qdrant 404, filtering to existing points and the counts, 500-ID batching, a non-2xx response (exit non-zero), a request timeout, the one reconnect on a closed socket, and a clean exit on `SIGTERM`.

**Why tombstone through the API rather than update rows in SQL:** the API writes the access and graph audit rows; a SQL update would be the one unaudited state change in the test suite.

**Why delete Qdrant points directly:** the product never removes points on tombstone, so without this the dense window keeps filling with tombstoned smoke chunks. The points belong to fixture chunks tombstoned in the same stage.

**Alternatives considered:**
- *Token only, no prune.* Fixes the lexical leg, but not the dense window or the review queue, and the stack keeps growing. Rejected.
- *Prune at the end of each run.* A run that is killed, times out or fails leaves its data, which is how stacks accumulate it. The roadmap item asks for cleanup at the start.
- *A separate Qdrant collection or tenant for smoke.* Would need per-run configuration and would no longer test the default path. Rejected.

### D3. Prune only what is unique to a fixture prefix

The graph step touches only the chat stub's concepts, `Smoke catalogue <id>` and `Context windows <id>`, matched by exact name for each selected prefix's ID, and the edges with either endpoint at them. Their names contain the prefix's ID, so no later ingest re-creates them and the graph writers' missing un-tombstone (Context) can't bite. Graphifyy concepts and edges are shared across every copy and don't accumulate; cloud-mode concepts may be shared with other data. Neither is pruned.

A name alone doesn't prove ownership: a user's document can mention `Smoke catalogue <id>`, and a real repository can be named `opencg-smoke-<something>`. D7 adds the evidence rules that decide which of these concepts and edges a prefix owns.

### D4. A prefix is kept while its directory exists, up to a maximum age

Each run deletes its directories in its exit trap, so a present directory means its run may still be going, typically a hand-run `fixture.sh create` + `ingest` being debugged in the same container. The maximum age catches directories a killed run left behind; the age is `max(updated_at)` over the prefix's entities. Recreating the ingestion container wipes `/tmp`, so after a recreate every earlier prefix counts as finished; that is why smoke and e2e must not overlap (Context).

### D5. Its own deadline, resumable, and stopped cleanly

The prune runs under `run_timed` with `SMOKE_PRUNE_TIMEOUT_SECONDS` (default 120). `run_timed` changes in three ways, which every stage benefits from:

- **Capped deadline:** a stage's deadline is the smaller of its own and the overall budget left. If no budget is left, the stage fails at once instead of starting a timer with a negative interval.
- **Clean stop:** today `run_timed` signals only the background subshell (`run.sh:128-145`), so a foreground child such as `python3 tests/smoke/prune.py` would keep sending requests after the runner exits. Every stage is a bash function, so `setsid` (which execs a program) can't start it, and it isn't on macOS anyway. Instead `run_timed` turns on job control (`set -m`) just for the launch, starts the stage in the background with `</dev/null` so it gets its own process group, records `$!`, and turns job control off again. On timeout, and in `cleanup()` (`run.sh:91-106`) when the runner exits for any reason, it sends `TERM` to the group (`kill -TERM -- -$ACTIVE_PID`), then polls `kill -0 -- -$ACTIVE_PID` until the group is gone, sending `KILL` after a 5-second grace. Waiting on the subshell alone isn't enough, because it dies at once on `TERM` while its children may not. The stage timer is tracked in a global and stopped in `cleanup()` too, before `auth_cleanup` removes the token files. `prune.py`'s `SIGTERM` handler raises `SystemExit(143)` at once. A handler that raises interrupts a blocking socket read; one that only sets a flag would not, because Python retries interrupted system calls (PEP 475) and the request would run to its socket timeout.
- **Resume hint:** a stage can pass a hint printed on failure. The prune's hint is `tests/smoke/fixture.sh prune`, which works in either auth mode (D2 step 1) and has no deadline.

Every request in the helper and every `curl` in `fixture_prune` has a timeout. Each step skips what is already done, so a stage that times out on a large backlog has still made progress.

### D6. Shared with e2e through `fixture.sh`

`PIPELINE_URL`, `QDRANT_URL` and `psql_value` move from `run.sh` to `lib.sh`. `fixture.sh prune [KEEP_ID…]` runs `auth_init`, sets `trap auth_cleanup EXIT`, and calls `fixture_prune`. The e2e global setup calls it before `create` and logs its output. Playwright runs no teardown when global setup throws, so every setup step after the overlays are applied runs in a `try`: on failure the setup removes the run's fixture copies and restores the stack (unless `E2E_KEEP_OVERLAY=1`), then rethrows. In CI, where `make smoke` runs first, the e2e prune removes the smoke run's leftovers, and the next smoke removes e2e's.

`fixture-cli.ts` runs `fixture.sh` with `spawnSync` (`fixture-cli.ts:7-16`), which shows nothing until the command exits. On a large backlog the e2e setup therefore looks idle while it prunes. We accept that, rather than make e2e stream output, because after the first prune each run removes only one earlier run (about a second); the docs say to clear an old backlog with `fixture.sh prune` first, which prints as it goes.

### D7. Prune only what a prefix provably owns

A source URI under `git://opencg-smoke-` doesn't prove a prefix is a fixture copy: `git.py` builds it from the repository's basename alone, so a real repository named `opencg-smoke-tests` gets one, and entity and chunk IDs come from the tenant and source URI only (`git.py:65`, `pipeline_runner.py:356-373`), not the commit.

- **The registry.** `fixture_create` and `fixture_add_phrase` record every commit they make, by fixture ID, in `opencg_smoke.fixture_copy`, a schema of the test harness's own in the stack's Postgres (so every run, suite and checkout on the stack shares it, and recreating a container keeps it). A commit is recorded before anything is ingested from it.
- **Entities.** A prefix owns an entity under its URI prefix, in the tenant, whose `source_revision` is one of its recorded commits.
- **Concepts.** It owns one of its two stub concepts if the concept was first seen in an owned entity (`source_entity_id`), and no edge at the concept, live or tombstoned, has evidence from an entity it doesn't own (tombstoned or not). A concept a user's document also supports is that document's too, even after its edge is tombstoned.
- **Edges.** It owns an edge at one of its stub concepts (first seen in an owned entity) if the edge has evidence and all of it comes from owned entities.
- **At the change itself.** Ownership is checked again where each change is made, because an ingest of a real repository with a prefix's name and path can reuse its IDs mid-prune. Each tombstone batch is selected right before it is sent. An entity tombstone carries the `updated_at` the prune selected; the delete route returns the row's `updated_at` from the same `UPDATE` (`catalog.tombstone` doesn't change it, and every ingest sets it), so `prune.py` stops and names a row written after the check. Re-ingesting that repository clears the tombstone (`catalog.insert_entity` sets `tombstoned_at = NULL`). A Qdrant point is deleted with a filter on its ID, its `text` payload (the chunk's text, which equals the entity's `body`) and its `tenant`, so a point an ingest rewrote is never deleted, even between the lookup and the delete.

**Why detect, not prevent, at the entity tombstone:** preventing it needs a conditional tombstone in the pipeline API (for example, an expected commit), which is a product change and a non-goal here. The window is now one API call, and the prune stops loudly if it is ever hit.

**Alternatives considered:** a metadata flag or reserved classification on fixture entities (would change what the smoke ingests and asserts on, and a user could set either); tombstoning in SQL with an ownership predicate (unaudited, which D2 rejects).

### D8. Copies made before the registry

Commits are recorded only since D7, so copies earlier versions left on a stack are never pruned, and can still crowd e2e's candidate tab. `fixture.sh adopt [--yes]` registers them once, by explicit choice. It offers each unrecorded commit, in the tenant, whose entities look exactly like a fixture copy:

- every entity at the commit is `README.md` or `context_tools.py` (or a chunk of one) under `git://opencg-smoke-<id>/`;
- its README at that commit has `Smoke run: <id>` on a line of its own, optionally followed by ` (token smk…)`, and the fixture's `The amber-context protocol` paragraph.

It lists them (ID, commit, entities, age) and registers them only after a `y` at a terminal, or with `--yes`; without either it registers nothing and exits 1. The insert applies the same rules again, limited to the listed commits. The prune's own rules (D7) still apply afterwards.

**Why opt-in:** the markers are strong but not proof, so a person confirms the list once, rather than every prune trusting them.

### Measurement

This change is not a benchmark row. It is kept if:

1. **Reproduce first.** Build a backlog on a local stack: at least 50 copies ingested with a `fixture.sh create` + `ingest` loop (each leaves an unpromoted 0.99 and 0.9 candidate, and is much faster than a full smoke), plus a few real `make smoke` runs. Fifty is the size that matters: about 49 unpromoted 0.99 candidates push e2e's 0.9 edge off the 50-row candidate tab, so a smaller backlog (30 `oidc` smoke runs leave only about 30) wouldn't exercise that failure. Then five `make smoke` runs and one `make e2e` should show at least one crowding failure at a current-run lookup. If none does, stop and report to the owner before implementing D2.
2. **After the change, on that stack,** the first `make smoke` prunes the backlog within its deadline (or after one `fixture.sh prune`) and passes. Then 10 consecutive `make smoke` runs pass, each pruning exactly the previous run's prefixes (two in `oidc` mode, one in `none` mode), and `make e2e` passes after them.
3. `make smoke && make e2e` pass in CI.

## Risks / Trade-offs

- **The prune deletes data a developer wanted** → it touches only what a prefix provably owns (D7), in the configured tenant, checks ownership again at each change, and prints counts. Copies made before the registry are pruned only after `fixture.sh adopt` lists them and someone confirms (D8).
- **A real repository with a fixture copy's name and path is ingested mid-prune** → its Qdrant points are never deleted (D7's filter); if an entity is rewritten between the check and its tombstone, the prune stops and names it, and ingesting that repository again restores it. Preventing it outright needs a conditional tombstone in the API (D7).
- **Concurrent prunes** → each run tags its in-container Qdrant helper with its own tag, so stopping one never stops another's.
- **A slow first run on a very old stack** → D5: capped and resumable; `fixture.sh prune` clears a backlog once without a deadline.
- **Old graphifyy, cloud and pre-change state is left** → shared graphifyy concepts don't grow; cloud-mode candidates grow by at most a few per `make smoke-cloud`. Not worth the un-tombstone risk.
- **Audit tables grow with prune rows** → about 20 rows per pruned prefix, alongside the retrieval audit rows each run already writes. The tables are append-only by design.
- **Direct Qdrant deletes drift from what the product does** → only for fixture chunks tombstoned in the same stage. If tombstones later remove points, the Qdrant step (D2 step 3.3) deletes nothing and can be dropped.
- **A recreated ingestion container prunes a run in progress** → only when smoke and e2e overlap, which already breaks both (Context). The docs say not to overlap them.

## Owner Decisions

The proposal's open questions, settled when the owner approved it:

1. **Decided by the owner, 2026-12-02:** the test scripts delete fixture points from Qdrant directly (D2 step 3.3). Making tombstones remove points in the product stays out of this change.
2. **Decided by the owner, 2026-12-02:** a copy whose folder survived is pruned once its newest entity is two hours old (`SMOKE_PRUNE_MAX_AGE_SECONDS`, default 7200; D4).
3. **Decided by the owner, 2026-12-02:** no `make smoke-prune` target; `tests/smoke/fixture.sh prune` is the standalone command (D5, D6).
4. **Decided by the owner, 2026-12-02:** the code writer's re-ingest of a tombstoned concept (`graph_writer.py:126-162`) becomes its own roadmap item, `fix-concept-tombstone-consistency`. This change only avoids that path.
5. **Decided by the owner, 2026-12-02:** edges left live after a concept is tombstoned (`graph.py:194`, `graph.py:346-399`) join the same item, `fix-concept-tombstone-consistency`. The prune works around it by tombstoning edges first.
6. **Decided by the owner, 2026-12-02:** option (a), the full plan as designed. The roadmap item's Size is now M.
