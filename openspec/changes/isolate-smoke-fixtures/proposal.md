## Why

Roadmap item `isolate-smoke-fixtures` (Now band, Size S, from the `add-identity-and-opa` verification on 2026-11-23). Leftover smoke fixtures with identical text can push the current run's documents out of the top results, so `make smoke` fails intermittently on long-lived stacks.

Every smoke run ingests the same committed fixture under a new `git://opencg-smoke-<run-id>/` prefix and only removes the fixture directory on exit; the catalogue rows, Qdrant points, concepts and candidate edges stay. The run then asks for the fixed text `amber-context protocol` and asserts that a current-run fragment comes back:

- **Dense leg:** `/retrieve` and `/search/vector` fetch `2 × top_k` points from Qdrant and only then drop tombstoned ones (tombstoning never touches Qdrant). After a few dozen runs, identical older chunks fill that window and the current run's chunk is cut before it can rank.
- **Lexical leg:** the query has no run-specific word, so every older copy matches it equally.
- **Review queue:** the smoke looks for its candidate edge in `/graph/edges?state=candidate&limit=200`, ordered by confidence. Older runs' edges, with the stub's identical confidence, eventually push it past 200.

CI builds a fresh stack for each job, so the `stack` check stays green; the failures hit developers and the verification of every proposal that runs `make smoke` against a stack it has used before. This change is outside the benchmark programme's measured rows, but it is in the Now band because every Now item's workflow ends in `make smoke && make e2e`, and a flaky smoke slows all of them.

## What Changes

- **Run-unique query text and content.** Each run derives a single-word run token from its run ID (lowercase letters and digits only, so the text search keeps it as one word). `fixture_create` stamps the token into the README paragraph that holds `amber-context protocol` and into the code file's module docstring, so every chunk carries it. Every smoke query that expects current-run content adds the token: `/retrieve`, `/search/vector`, the post-tombstone check and the MCP calls, including the `smoke-obs` traced call.
- **Prune earlier runs at the start of a run.** A new stage, before the fixture is built, finds every smoke run other than the current one whose fixture directory is gone from the ingestion container (or that is older than a maximum age), and for each:
  1. tombstones its live entities through `DELETE /entities/{id}`, audited like any other tombstone;
  2. tombstones its graph edges and concepts through the graph API, but only those with no evidence or relationship outside the runs being pruned;
  3. deletes its entities' points from the Qdrant git collection, by entity ID, including points of entities tombstoned earlier (the smoke's own tombstone check leaves one per run).

  The stage reports what it pruned, has its own deadline, and is safe to rerun. A run that is still going (smoke and e2e running side by side) keeps its fixture directory and is never pruned.
- **One helper for both suites.** The token and the prune live in `tests/smoke/lib.sh`; `tests/smoke/fixture.sh` gains `prune` and `token` commands; the admin UI e2e global setup calls `fixture.sh prune` before it creates its fixture, because e2e copies use the same prefix and accumulate the same way.
- **Spec fix-up.** The `Repeated runs are isolated` scenario still names the pre-rename `git://hive-mind-smoke-<run-id>/` prefix; the modified requirement uses `git://opencg-smoke-<run-id>/`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `smoke-testing`: the fixture requirement gains run-unique content and queries; new requirements cover selecting, pruning (audited, bounded and resumable) and sharing the prune of earlier runs at the start of a run.

## Impact

- **Code:**
  - `tests/smoke/lib.sh`: `fixture_token`, the token stamp in `fixture_create`, `fixture_prune`;
  - `tests/smoke/fixtures/knowledge-repo/README.md` and `context_tools.py`: a `SMOKE_RUN_TOKEN` placeholder;
  - `tests/smoke/run.sh`: the prune stage and the token in every current-run query;
  - `tests/smoke/fixture.sh`: `prune` and `token` commands;
  - `services/admin-ui/e2e/global-setup.ts`: call `prune` before `create`. The e2e specs that assert on current-run content already put the run ID in their queries and stay unchanged; their `limit=200` entity and edge lookups gain from the prune.
- **Stacks:** the first run on a long-lived stack prunes its whole backlog (possibly thousands of API calls), then each run prunes only the run before it. Pruning writes tombstone rows to `access_audit_log` and `graph_audit_log`.
- **Not affected:** the demo smoke (`make demo-smoke`, `make demo-corpus-smoke`): the packs and corpus use fixed source URIs per folder, so re-seeding updates the same entities instead of adding copies, and `make demo-reset` already tombstones them. CI's jobs, which start from an empty stack. Product behaviour: no API, schema or retrieval change.
- **Roadmap neighbours:**
  - `tombstone-deleted-git-files` tombstones files deleted from a repository that is re-ingested; smoke runs are separate repositories, so it would not clean them up, and this change does not pre-empt it;
  - `improve-retrieval-basics` changes the lexical text-search configuration; the run token is letters and digits, so it stays one word under either configuration;
  - `add-benchmark-harness` benefits indirectly: a benchmark stack that also ran `make smoke` no longer carries an ever-growing set of smoke documents.
