## Context

The showcase packs (`add-showcase-seed-packs`) established how demo data is loaded:

- **Ingestion:** `demo/scripts/seed.sh` copies each `<pack>/<class>` folder inside the ingestion container to `/tmp`, commits it, and ingests it with `opencg_ingestion.cli git … --classification`. The demo overlay allows local paths under `/tmp`.
- **Access:** domain roles, personas and service accounts come from `demo/personas.json`, and are created with `kcadm` against the bundled Keycloak. `confidential_domains` lives in `infra/opa/data/opencg.json`, because OPA can't merge a second data file into the same list. The packs' three domains were added there; D7 moves every demo domain out of it.
- **Reset:** `make demo-reset` selects a pack's entities by exact source URI prefix (`git://opencg-demo-<pack>-<class>/`).

The Juniper Bay corpus holds 1,524 Markdown documents (101 public, 910 internal, 513 confidential, 8.2 MB) under `corpus/<division>/<class>/`, spread over 14 divisions. Each document has YAML front matter (`id`, `classification`, `refers_to`, …). The corpus also has 345 questions and 1,964 facts with 2,750 leak terms. It has no releases yet.

At the default chunking (2,000 characters, 200 overlap), the corpus comes to about 4,600 chunks. Text extraction makes one chat call per chunk, one after another, with a 30-second timeout.

## Goals / Non-Goals

**Goals:**
- One command loads a pinned, verified corpus version on a laptop, alongside the packs.
- Every division's confidential folder is protected, and `demo-reader` provably gets nothing confidential across all 345 questions.
- The benchmark harness gets a stable corpus path, per-division principals and a leak scorer it can reuse.

**Non-Goals:**
- Changing retrieval, chunking or front-matter handling. Those are `improve-retrieval-basics` and `add-document-links`.
- Adding questions or superseded documents. That is `add-benchmark-harness`, in the corpus repository.
- Office formats or the SharePoint connector.
- Loading the corpus in CI.
- A corpus reset target. See open questions.

## Decisions

### D1. Releases with a pinned checksum, not git clones or GitHub source archives

`demo/corpora.json` maps `juniper-bay` versions to a release-asset URL, its SHA-256 and the corpus's division list. The loader:

1. downloads the asset to `demo/.corpus/juniper-bay-<version>.tar.gz`;
2. verifies the checksum, and deletes the file and stops on a mismatch;
3. unpacks it to `demo/.corpus/juniper-bay-<version>/`.

`CORPUS=juniper-bay` with no version means the newest pinned version.

A seed and a corpus check can prepare the same version at once. Each run downloads and unpacks in its own temporary folder under `demo/.corpus/`, writes the verified marker inside the unpacked tree, and moves it into place in one rename; if another run got there first with a verified copy, that copy is kept.

*Why:* a benchmark result has to name the exact data it ran on. GitHub's auto-generated source archives are not guaranteed to be byte-stable, so their checksums can drift. An uploaded asset is fixed.

*Alternative:* cloning at a tag. That needs git and network access at seed time and gives no checksum, and a tag can be moved.

### D2. `CORPUS_DIR` for corpus development

`CORPUS_DIR=<path>` loads a local checkout instead. There is no checksum check, and the seed prints a warning that the result is not reproducible. Benchmark reports will record whether a pinned version or a local directory was used.

The checkout is copied to `demo/.corpus/local-<digest>`, named by a SHA-256 of its files, so an edited checkout never overwrites the copy a running seed reads. After a successful corpus load, the seed records the loaded folder in `demo/.corpus/.seeded`. `make demo-corpus-smoke` stops if the corpus it was asked to check is not that one, so an edited checkout can't pass for the one the stack holds. A pinned corpus seeded before the record existed is assumed, with a note, because its content is fixed by its checksum.

### D3. Host download, read-only mount, the same ingest path as the packs

The demo overlay mounts `demo/.corpus` read-only at `/opt/opencg/demo-corpus`, and `make demo-up` creates the directory first. Each corpus folder is copied to `/tmp/opencg-corpus-<division>-<class>`, committed and ingested exactly as the packs are, which gives source URIs `git://opencg-corpus-<division>-<class>/…`. That is 42 ingest runs: 14 divisions × 3 classes.

*Why:* this reuses a path that is already tested: entity IDs are stable, so re-seeding creates no duplicates. Every run re-embeds every chunk, though, so a corpus re-seed takes as long as the first load (measured: 14 minutes, then 12); re-seeding without `CORPUS` leaves the loaded corpus in place. The distinct prefix keeps `demo-reset`'s pack prefixes from ever matching corpus entities.

### D4. Text extraction off by default for the corpus

Corpus runs pass `OPENCG__PROVIDERS__EXTRACTION__ENABLED=false` unless `CORPUS_EXTRACT=1` is set. With extraction on, the seed first prints the chunk count, an estimated cost from `observability.pricing` and the estimated time. It reads the extraction switch and the chat provider and model inside the ingestion container, with the same environment the ingest runs get, so `opencg.yaml` and `.env` both count. If they turn extraction off, the seed stops before changing anything, rather than promising extraction it won't do.

*Why:* serial extraction at about 4,600 chunks would take hours. Retrieval doesn't use the graph yet. The graph work in the programme (`add-document-links`) builds edges from declared links, with no model involved. The packs keep extraction on, as before.

### D5. All 14 divisions in policy and personas, always

- **Policy:** `capital-markets`, `commercial`, `compliance`, `corporate`, `digital`, `finance`, `hr`, `insurance`, `risk`, `technology` and `treasury` become confidential domains on the demo stack (D7), with a policy test for each.
- **Roles:** `demo/personas.json` gains their domain roles.
- **Service accounts:** one per division without one, `opencg-demo-<division>` with `reader` plus the division role. The existing `opencg-demo-advisor`, `-payments-ops` and `-branch` accounts serve wealth, payments and retail.
- **`demo-compliance`** gets every domain role.

These are created on every seed, with or without `CORPUS`. A domain role grants nothing until documents carry that classification.

*Why:* a single persona set keeps `sync_roles` simple, because it already removes stale managed roles. A corpus-only persona file would need a second managed set.

*Alternative:* create them only when `CORPUS` is set. That would mean a second, partial seed would strip roles that the first one granted.

The domain list is duplicated in `corpora.json`. A seed check fails if any corpus division is missing from the demo policy data or `personas.json`.

### D6. `make demo-corpus-smoke`: a deterministic leak and coverage check

The smoke check runs by hand after a corpus seed, retrieving only, with no chat-model calls. Each retrieval still embeds its question with the local embedding model, so Ollama must be up:

1. **Counts.** Live entities under the corpus prefixes, by classification, match `catalogue/documents.yaml` (101 / 910 / 513). A catalogued document missing from the corpus fails the count, and the seed's check before ingest, rather than shrinking the expected count.
2. **Leaks.** For every question, `POST /retrieve` as `opencg-demo-reader` returns no fragment classified `confidential:*`, and no corpus fragment's text matches a leak term from `facts/` (the same case-insensitive word-boundary matching as `checks/check.py`). Any hit fails the check, and so does a corpus that yields no confidential leak terms, because otherwise the check would pass with nothing checked. Leak terms are matched only in fragments from corpus sources (`git://opencg-corpus-…`). The facts and their terms describe the corpus's world, and a demo pack's public text can use the same generic phrase: on v1.0.0, the confidential term "4 business days" also appears in a public retail pack document about cheque holds. A pack fragment is still checked for a `confidential:*` classification.
3. **Coverage.** For every question with a division `persona_domain`, retrieval as that division's service account is checked for the `answer_doc` among the fragments. Questions whose `persona_domain` is `public` or `internal` are retrieved as `opencg-demo-reader`. The check reports the hit rate overall and by division. **This is information, not pass or fail.** It is the first recall@k number the benchmark will improve on.

The leak-term matching lives in a small Python module under `demo/scripts/`, so `add-benchmark-harness` imports it instead of copying it.

### D7. Demo domains only in a demo policy overlay

The demo's 14 confidential domains (the packs' `wealth`, `payments` and `retail`, and the 11 other corpus divisions) live in `infra/opa/demo/opencg-demo.json`, under a top-level `demo` key. The base data, `infra/opa/data/opencg.json`, keeps only `legal`. The demo compose overlay mounts `infra/opa/demo/` read-only at `/policy/demo` and adds that path to OPA's command, which is otherwise the base command. No other stack loads it.

- **Policy:** `opencg.common.confidential_domains` is the union of `data.confidential_domains` and `data.demo.confidential_domains`. The entitlement package and the known roles use that set.
- **Revision:** the demo file carries its own revision, `demo.meta.revision`, the hash of the policies, `data/` and `demo/`. A decision echoes it when the overlay is loaded, and the base revision otherwise, so an audit row names the rules that made the decision. `make opa-revision` writes both, and `make opa-test` checks both.
- **Seeding:** `demo-seed` recreates `opa` with the overlay, instead of restarting it, then asks OPA for one demo decision. If the stack was started without the overlay, the seed stops and says to run `make demo-up`.
- **Tests:** a Rego test masks the overlay and checks that every demo domain is an unknown domain, so a principal holding a plain group called `hr` gets nothing confidential. Script tests check that the base data names no demo domain, and that only the demo overlay loads `infra/opa/demo/`, with the base command plus that path.

*Why:* review of the programme pull request ([#10](https://github.com/Intelliware/opencg/pull/10)). With the names in the base data, a production IdP group called `hr`, `finance` or `risk` opened `confidential:<division>` content, even without `reader`. The demo's division names are not every deployment's.

*Alternative:* a second file at the data root with its own `confidential_domains`. OPA refuses to merge two files that set the same key, which is why the base file held the list. A separate key in a demo-only file avoids that. Overriding the whole data mount in the overlay would duplicate the base data.

### Measurement

This change loads data and is not a benchmark row. It is kept if:

- a fresh clone seeds the pinned corpus without error;
- the counts match;
- `make demo-corpus-smoke` reports **zero** leaks across all 345 questions as `demo-reader`.

The coverage numbers are recorded in the pull request as openCG's starting point for retrieval. `add-benchmark-harness` turns them into the published baseline.

## Risks / Trade-offs

- **Seeding time and disk.** Embedding about 4,600 chunks on CPU Ollama takes minutes, not seconds, and the unpacked release is about 10 MB. → The docs give measured timings and say to re-seed without `CORPUS` unless the corpus changed.
- **Front matter is embedded with each document.** The first chunk of every document carries its YAML. That may help or hurt retrieval; `improve-retrieval-basics` measures it.
- **Leak-term false positives.** A term that also appears in public text could flag a false leak. → Inside the corpus, the corpus checker already treats cross-division matches as warnings, and a false positive there is fixed in the corpus's fact data. Outside the corpus, the smoke check doesn't match leak terms at all (D6). This was decided by the owner on 2026-12-07 after better ranking put a public pack document containing "4 business days" in the reader's top 10. The cost: a confidential figure copied into a pack document would not be caught by its term. The classification check still catches any confidential pack fragment, and the packs have their own leak checks in `make demo-smoke`.
- **Two repositories move together.** A corpus release that renames divisions would break the loader. → The division list in `corpora.json` is checked against the unpacked folders before any ingest.
- **The corpus competes with the packs.** With both loaded, two of `make demo-smoke`'s reader-referral checks (wealth-1, retail-1) rank a corpus procedure above the pack's referral document. CI never loads the corpus, so CI is unaffected; the docs say to run the scripted pack demo on a stack without the corpus. This is also the argument for a corpus removal command (open question below).
- **Keycloak gets 11 more service accounts** on every demo seed. This is dev only, and they are cheap.

## Open Questions

- **Corpus removal.** Should there be a `make demo-reset CORPUS=…`, or is "start a fresh stack" enough for a benchmark dataset? Proposed answer: leave it out of this change. The competition with the pack scripts (above) shows a need, so propose it as a follow-up if the demo or benchmark work needs pack-only and corpus stacks side by side.
