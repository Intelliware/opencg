## 0. Roadmap

- [x] 0.1 Set `add-demo-corpus` in `ROADMAP.md` to `proposed`, with Owner, and its Capabilities to `new: demo-corpus` (proposal, Modified Capabilities)
- [ ] 0.2 On approval, set it to `in-progress`

## 1. Corpus release (Intelliware/juniper-bay-corpus, its own pull request)

- [ ] 1.1 Add a release workflow. On a `v*` tag, it builds `juniper-bay-corpus-<version>.tar.gz` from `corpus/`, `questions/`, `facts/`, `catalogue/`, `LICENSE` and `README.md`, with deterministic tar settings: sorted names, fixed mtime, owner and mode. It runs `checks/check.py` first and uploads the archive and its `.sha256` as release assets
- [ ] 1.2 Build the archive twice locally, and confirm both builds have the same checksum
- [ ] 1.3 Update the corpus's "Using it with openCG" page and README for the loader. Tag `v1.0.0` **after owner approval**

## 2. Manifest, download and verify

- [ ] 2.1 `demo/corpora.json`: `juniper-bay` → `1.0.0` → URL, SHA-256 and the 14 divisions
- [ ] 2.2 `common.sh`: parse `CORPUS=<name>[@<version>]`, defaulting to the newest pinned version. Download to `demo/.corpus/`, verify the SHA-256 (delete the archive and stop on a mismatch), and unpack. Skip the download when a verified unpacked copy exists. Support `CORPUS_DIR` with its warning. Add `demo/.corpus/` to `.gitignore`
- [ ] 2.3 Check before ingest: every manifest division is a folder in the unpacked corpus, a confidential domain in the policy data, and a domain role in `personas.json`

## 3. Policy and personas

- [ ] 3.1 Add the 11 new divisions to `confidential_domains`, with one policy test each. Run `make opa-revision && make opa-test`
- [ ] 3.2 `demo/personas.json`: the 11 domain roles; service accounts `opencg-demo-<division>` for the 11; `demo-compliance` gets all 14 roles
- [ ] 3.3 Re-seed the packs on a stack seeded before this change, and confirm that `sync_roles` grants the new roles and that `make demo-smoke` still passes

## 4. Ingest

- [ ] 4.1 Demo overlay: mount `demo/.corpus` read-only at `/opt/opencg/demo-corpus`. `make demo-up` creates `demo/.corpus/`
- [ ] 4.2 `seed.sh`: after the packs, ingest the 42 corpus folders as `opencg-corpus-<division>-<class>`, with extraction off unless `CORPUS_EXTRACT=1`
- [ ] 4.3 With `CORPUS_EXTRACT=1`, print the chunk count, estimated cost from the pricing table, and estimated time before extracting
- [ ] 4.4 Count check after ingest: live entities under the corpus prefixes by classification against `catalogue/documents.yaml`
- [ ] 4.5 Confirm `make demo-reset PACK=retail` leaves corpus entities alone (prefix check), and that a second `make demo-seed CORPUS=…` creates no duplicates

## 5. Corpus smoke check

- [ ] 5.1 `demo/scripts/leakterms.py`: load the facts' leak terms and match them the way `checks/check.py` does. Add unit tests in `scripts/tests/`, with fixed fixtures: a hit, a near miss, and case and word boundaries
- [ ] 5.2 `demo/scripts/corpus-smoke.sh` and `make demo-corpus-smoke`:
  - not-seeded guard;
  - counts;
  - every question as `opencg-demo-reader` (no `confidential:*` fragment and no leak term, or fail with question, term and source);
  - coverage as the persona the question's domain names, overall and per division, reported only
- [ ] 5.3 Prove the check fails: run it with a deliberately mis-classified folder (a confidential folder ingested as `internal`) and confirm it goes red with the leak reported. Then re-seed and confirm it goes green

## 6. Docs

- [ ] 6.1 `docs/DEMO.md`: a "Load the bank-scale corpus" section covering prerequisites, `make demo-seed CORPUS=juniper-bay`, measured time and disk, extraction and its cost, `make demo-corpus-smoke` and what its numbers mean, `CORPUS_DIR`. Run `make check-docs`
- [ ] 6.2 `CHANGELOG.md` entry

## 7. Verify and ship

- [ ] 7.1 Fresh clone: `make demo-up && make demo-seed CORPUS=juniper-bay && make demo-corpus-smoke`. Record the timings and the coverage numbers in the pull request
- [ ] 7.2 `make ci-static`, `make test-scripts`, `make opa-test`, `make demo-smoke` and `make smoke` are green. CI is unchanged and never downloads the corpus
- [ ] 7.3 `openspec validate add-demo-corpus --strict`. Commit, push, open the pull request
- [ ] 7.4 After merge: `openspec archive add-demo-corpus`, and delete the roadmap item in the same pull request
