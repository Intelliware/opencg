## Why

Roadmap item `isolate-smoke-fixtures` (Now band, Size S, from the `add-identity-and-opa` verification on 2026-11-23). Leftover smoke fixtures with identical text can push the current run's documents out of the top results, so `make smoke` fails intermittently on long-lived stacks.

Every smoke and e2e run ingests the same committed fixture under new `git://opencg-smoke-<id>/` prefixes and only removes the fixture directories on exit; the catalogue rows, Qdrant points, concepts and candidate edges stay. The run then asks for the fixed text `amber-context protocol` and asserts that a current-run fragment comes back:

- **Dense leg:** `/retrieve` and `/search/vector` fetch `2 × top_k` points from Qdrant and only then drop tombstoned ones (tombstoning never touches Qdrant). After enough runs, identical older chunks fill that window and the current run's chunk is cut before it can rank.
- **Lexical leg:** the query has no run-specific word, so every older copy matches it equally.
- **Review queue:** candidates are ordered by confidence, then newest first; the API lookups read 200 and the admin UI's candidate tab reads 50. Each run's own 0.99 edge is the newest at the top confidence, so smoke's and e2e's promote targets are safe. But e2e's 0.9 `derived_from` reject target sits behind every older 0.99 candidate. Those pile up from copies nobody promotes: every `oidc` smoke run's confidential:legal copy, every e2e run's UI-ingested copy, and runs that failed before promoting. After about 49 of them, e2e's graph test can no longer find its edge on the candidate tab.

CI builds a fresh stack for each job, so the `stack` check stays green. The failures hit developers, and the verification of every proposal that runs `make smoke && make e2e` against a stack it has used before. This change is outside the benchmark programme's measured rows, but it is in the Now band because every Now item's workflow ends in those two commands.

## What Changes

- **Run-unique query text and content.** Each fixture copy gets a single-word token derived from its ID (lowercase letters and digits only, so the text search keeps it as one word). `fixture_create` stamps it into every README paragraph and into each function's docstring in the code file, because code is chunked per function and a module docstring reaches no chunk. The confidential:legal copy's token replaces its separate legal phrase. Every smoke query that asserts on a copy's content adds that copy's token. A unit test proves every chunk carries the token.
- **Prune earlier copies at the start of a run.** A new smoke stage, before the fixture is built, selects earlier `git://opencg-smoke-` prefixes in the configured tenant that still have something live and whose fixture directory is gone (or that are older than a maximum age). It works in rounds of up to 25 copies, each step for the whole round, so every copy goes through these steps in order:
  1. deletes the copy's chunk points that exist in the Qdrant git collection, only while each still holds the chunk's text and tenant, waiting for the delete to apply;
  2. tombstones, through the pipeline API, the edges it owns at the chat stub's two concepts named after that copy;
  3. tombstones those two concepts, unless an edge links them to another document's evidence. Shared Graphifyy code concepts are never touched, because the graph writers can't bring a tombstoned shared concept back;
  4. removes the directory of a copy pruned for its age, stopping the prune if that fails, so a stopped prune still finds the copy finished;
  5. tombstones the copy's live entities through the pipeline API, last, so a stopped prune is picked up again, and stops if one was written again after it was checked.

  A copy owns only what was ingested from a fixture commit recorded in a small smoke-only table before ingest, so a real repository with a fixture-like name is never touched. Each round selects its copies again. `tests/smoke/fixture.sh adopt` records copies made before that table existed, after the user confirms.

  Every tombstone is audited. The prune sends tokens only when the running pipeline is in `oidc` mode, so it also works on an open-mode stack. A small standard-library Python helper makes the per-ID calls over kept-alive connections, with its own unit tests. The stage reports counts, has a deadline capped at the remaining smoke budget, stops its whole process group on timeout, and prints the command that resumes it.
- **Shared with e2e.** `tests/smoke/fixture.sh prune` runs the same prune without a deadline, and the admin UI e2e global setup calls it before it creates its fixture. If its setup fails after the overlays are applied, it removes its copies and restores the overlays. The settings and helpers it needs move from `run.sh` into `lib.sh`.
- **Spec fix-up.** The `Repeated runs are isolated` scenario still names the pre-rename `git://hive-mind-smoke-<run-id>/` prefix; the modified requirement uses `git://opencg-smoke-<run-id>/`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `smoke-testing`: the fixture requirement gains a token in every chunk and in every current-run query. New requirements cover which earlier prefixes are selected, how they are pruned (audited, run-unique graph objects only), the bounded and resumable stage, and sharing the prune with e2e.

## Impact

- **Code:**
  - `tests/smoke/lib.sh`: `fixture_token`, the token stamp in `fixture_create` and `fixture_add_phrase`, `fixture_prune`, plus `PIPELINE_URL`, `QDRANT_URL` and `psql_value` moved from `run.sh`;
  - new `tests/smoke/prune.py`;
  - `tests/smoke/fixtures/knowledge-repo/README.md` and `context_tools.py`: `SMOKE_RUN_TOKEN` placeholders;
  - `tests/smoke/run.sh`: the prune stage, the token in every current-run query, and `run_timed` capped at the remaining budget, stopping the stage's process group, with a resume hint;
  - `tests/smoke/fixture.sh`: `prune` and `adopt` commands;
  - `services/admin-ui/e2e/global-setup.ts`: call `prune` before `create`. The e2e specs stay unchanged;
  - unit tests for the token, for chunking the stamped fixture and for `prune.py`;
  - one line each in `docs/OPERATIONS.md` and `CONTRIBUTING.md`.
- **Stacks:** the first run on a long-lived stack prunes its whole backlog, or asks for one `fixture.sh prune`; after that each run prunes only the run before it. Pruning writes tombstone rows to `access_audit_log` and `graph_audit_log`.
- **Not affected:** the demo smoke (`make demo-smoke`, `make demo-corpus-smoke`): the packs and corpus use fixed source URIs per folder, so re-seeding updates entities in place, and `make demo-reset` tombstones them. Also unaffected: CI's jobs, which start from an empty stack, and product behaviour (no API, schema or retrieval change). Smoke and e2e still must not run at the same time: each already recreates the ingestion container the other uses.
- **Roadmap neighbours:**
  - `tombstone-deleted-git-files` tombstones files deleted from a repository that is re-ingested; each smoke copy is a separate repository, so it wouldn't clean them up, and this change doesn't pre-empt it;
  - `improve-retrieval-basics` changes the lexical text-search configuration; the token is letters and digits, so it stays one word under either configuration;
  - `add-benchmark-harness` benefits indirectly: a benchmark stack that also ran `make smoke` no longer carries an ever-growing set of smoke documents.
