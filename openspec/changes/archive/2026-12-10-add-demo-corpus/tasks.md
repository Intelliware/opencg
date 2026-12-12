## 0. Roadmap

- [x] 0.1 Set `add-demo-corpus` in `ROADMAP.md` to `proposed`, with Owner, and its Capabilities to `new: demo-corpus` (proposal, Modified Capabilities)
- [x] 0.2 On approval, set it to `in-progress`

## 1. Corpus release (Intelliware/juniper-bay-corpus, its own pull request)

- [x] 1.1 Add a release workflow. On a `v*` tag, it builds `juniper-bay-corpus-<version>.tar.gz` from `corpus/`, `questions/`, `facts/`, `catalogue/`, `LICENSE` and `README.md`, with deterministic tar settings: sorted names, fixed mtime, owner and mode. It runs `checks/check.py` first and uploads the archive and its `.sha256` as release assets ([juniper-bay-corpus#3](https://github.com/Intelliware/juniper-bay-corpus/pull/3))
- [x] 1.2 Build the archive twice locally, and confirm both builds have the same checksum (`e4103574…c042` both times)
- [x] 1.3 Update the corpus's "Using it with openCG" page and README for the loader. Tag `v1.0.0` **after owner approval**. Tagged on 2026-12-02 with owner approval; the release workflow published the archive and its checksum, `f1495915…7fe7`, which a local build from the tag reproduces exactly

## 2. Manifest, download and verify

- [x] 2.1 `demo/corpora.json`: `juniper-bay` → `1.0.0` → URL, SHA-256 and the 14 divisions. The SHA-256 is the published `v1.0.0` asset's (the first pin, from a build before a README edit, was replaced)
- [x] 2.2 `common.sh`: parse `CORPUS=<name>[@<version>]`, defaulting to the newest pinned version. Download to `demo/.corpus/`, verify the SHA-256 (delete the archive and stop on a mismatch), and unpack. Skip the download when a verified unpacked copy exists. Support `CORPUS_DIR` with its warning. Add `demo/.corpus/` to `.gitignore`. **Deviation:** the download, verify and unpack are in `demo/scripts/corpus.py` (run with the workspace Python, which has PyYAML), not in `common.sh`; unit tests cover the verified, mismatched and unknown-version paths
- [x] 2.3 Check before ingest: every manifest division is a folder in the unpacked corpus, a confidential domain in the policy data, and a domain role in `personas.json`

## 3. Policy and personas

- [x] 3.1 Make the 11 new divisions confidential domains, with one policy test each. Run `make opa-revision && make opa-test`. (Moved to the demo-only policy data by 8.1.)
- [x] 3.2 `demo/personas.json`: the 11 domain roles; service accounts `opencg-demo-<division>` for the 11; `demo-compliance` gets all 14 roles
- [x] 3.3 Re-seed the packs on a stack seeded before this change, and confirm that `sync_roles` grants the new roles and that `make demo-smoke` still passes. The roles, scope mappings and 11 service accounts were added to a stack seeded by `add-showcase-seed-packs`. **Finding:** with the corpus loaded, `make demo-smoke` fails two reader-referral checks (wealth-1, retail-1), because a corpus procedure outranks the pack's referral document. On a pack-only stack (CI's `stack` job) it is unaffected. Documented in `docs/DEMO.md` (Known limitations) and design (Risks)

## 4. Ingest

- [x] 4.1 Demo overlay: mount `demo/.corpus` read-only at `/opt/opencg/demo-corpus`. `make demo-up` creates `demo/.corpus/`
- [x] 4.2 `seed.sh`: after the packs, ingest the 42 corpus folders as `opencg-corpus-<division>-<class>`, with extraction off unless `CORPUS_EXTRACT=1`
- [x] 4.3 With `CORPUS_EXTRACT=1`, print the chunk count, estimated cost from the pricing table, and estimated time before extracting, then wait 10 seconds. (Implemented; not run live, because extraction over the corpus takes hours)
- [x] 4.4 Count check after ingest: live entities under the corpus prefixes by classification against `catalogue/documents.yaml`
- [x] 4.5 Confirm `make demo-reset PACK=retail` leaves corpus entities alone (prefix check), and that a second `make demo-seed CORPUS=…` creates no duplicates. 5,799 live corpus entities before the reset, after it, and after a second seed; no source URI duplicated. The second seed took 12m15s: every chunk is re-embedded, so the docs say to re-seed without `CORPUS` unless the corpus changed

## 5. Corpus smoke check

- [x] 5.1 `demo/scripts/leakterms.py`: load the facts' leak terms and match them the way `checks/check.py` does. Add unit tests in `scripts/tests/`, with fixed fixtures: a hit, a near miss, and case and word boundaries
- [x] 5.2 `demo/scripts/corpus-smoke.sh` and `make demo-corpus-smoke`:
  - not-seeded guard;
  - counts;
  - every question as `opencg-demo-reader` (no `confidential:*` fragment, and no corpus fragment with a leak term, or fail with question, term and source; see 7.5);
  - coverage as the persona the question's domain names, overall and per division, reported only
- [x] 5.3 Prove the check fails: run it with a deliberately mis-classified folder (a confidential folder ingested as `internal`) and confirm it goes red with the leak reported. Then re-seed and confirm it goes green. `corpus/hr/confidential` was ingested as `internal` under its own prefix: red, with 289 leaks reported by question, term and source. After its 66 entities were tombstoned through the API: green, 345 questions, no leaks

## 6. Docs

- [x] 6.1 `docs/DEMO.md`: a "Load the bank-scale corpus" section covering prerequisites, `make demo-seed CORPUS=juniper-bay`, measured time and disk, extraction and its cost, `make demo-corpus-smoke` and what its numbers mean, `CORPUS_DIR`. Run `make check-docs`
- [x] 6.2 `CHANGELOG.md` entry

## 7. Verify and ship

- [x] 7.1 Fresh clone: `make demo-up && make demo-seed CORPUS=juniper-bay && make demo-corpus-smoke`. Record the timings and the coverage numbers in the pull request. Run from the published release on the existing dev stack, with `demo/.corpus` emptied first (not on empty volumes, to keep the owner's dev data): downloaded, checksum verified, 42 folders loaded in 12m28s, counts match, no leaks across 345 questions, answering document in the top 10 for 319/345 (92.5%); the smoke check took 27 minutes
- [x] 7.2 `make ci-static`, `make test-scripts`, `make opa-test`, `make demo-smoke` and `make smoke` are green. CI is unchanged and never downloads the corpus. Locally: lint, typecheck, every test suite (Python 75/131/96, TypeScript 165, scripts 74), OPA 34/34, check-docs, check-roadmap, openspec-validate 17/17 and secrets-scan pass. `demo-smoke` with the corpus loaded: see 3.3
- [x] 7.3 `openspec validate add-demo-corpus --strict`. Commit, push, open the pull request
- [x] 7.4 After merge: `openspec archive add-demo-corpus`, and delete the roadmap item in the same pull request (Done: merged as #12 and #13, archived on 2026-12-10.)
- [x] 7.5 Owner decision (2026-12-07): match leak terms only in corpus fragments, so a generic phrase in a public pack document isn't reported as a leak (design D6, Risks). `fragment_leaks` in `corpus.py`, with unit tests for a corpus hit, a pack fragment carrying a leak term, and a confidential pack fragment

## 8. Review fixes ([#10](https://github.com/Intelliware/opencg/pull/10))

- [x] 8.1 Move every demo confidential domain (packs and corpus divisions) from `infra/opa/data/opencg.json` to the demo-only `infra/opa/demo/opencg-demo.json`, loaded only by the demo compose overlay (design D7). The policy unions the two lists. The demo file has its own revision, and `make opa-revision` and `make opa-test` handle both. `demo-seed` recreates `opa` and checks that a demo domain is granted. Rego tests check that, with the base data only, no demo domain is granted to a plain group name, and script tests check the compose wiring. Run `make opa-revision && make opa-test`
- [x] 8.2 `corpus.py counts` and `prepare` fail on a catalogued document missing from the corpus, instead of leaving it out of the expected counts
- [x] 8.3 `corpus.py smoke` fails before retrieving when `facts/` yields no confidential leak terms
- [x] 8.4 Download and unpack in a per-run temporary folder and publish the verified tree in one rename, so a concurrent seed and check never share an archive or staging folder. Copy a `CORPUS_DIR` checkout to `demo/.corpus/local-<digest>`
- [x] 8.5 `seed.sh` records the loaded corpus folder in `demo/.corpus/.seeded`; `corpus-smoke.sh` stops if the corpus asked for is not the one recorded
- [x] 8.6 With `CORPUS_EXTRACT=1`, read the extraction switch and chat provider and model from the ingestion service's own settings, before anything changes; stop if extraction is off, and price the estimate by provider and model
- [x] 8.7 Say in the spec, design and docs that the corpus check makes no chat-model calls but still needs the embedding model; align the CHANGELOG, proposal and task 5.2 with the corpus-scoped leak-term match
