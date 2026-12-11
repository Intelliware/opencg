The phases run in this order: roadmap; pins and preparation; seeding and the CI guard; harness hooks; public runs; scorecards; docs; offline checks; then the live, paid and owner tasks; and the archive.

## 0. Roadmap

- [x] 0.1 Set `add-public-benchmarks` in `ROADMAP.md` to `proposed`, with Owner; correct its Capabilities to `benchmark` (in flight in `add-benchmark-harness`)
- [x] 0.2 On approval, set it to `in-progress` and record the approval in `proposal.md`

## 1. Pins and preparation

- [x] 1.1 `demo/public-sets.json`: MultiHop-RAG (`2024-01-30`, Hugging Face revision `71ac0d0…`, both files' SHA-256) and FiQA (`2021-02-11`, BEIR's `fiqa.zip` SHA-256), each with licence, licence URL, source and attribution; FiQA with `acknowledge: "non-commercial"` (D1, D2)
- [x] 1.2 `demo/scripts/public_sets.py` (standard library only): `prepare` (lock, download, checksum refusal, the FiQA acknowledgement, deterministic conversion, `.verified-sha256` and `.tree-sha256`, publish by rename, reuse or rebuild), `count` and `check` (D2)
- [x] 1.3 Tests in `scripts/tests/` on small fixtures in each source's shape served from a temporary directory: conversion output and determinism, metadata in the MultiHop-RAG text, evidence mapped by URL and deduplicated, checksum mismatch, unknown version, the acknowledgement, an edited tree rebuilt; nothing downloaded

## 2. Seeding and the CI guard

- [x] 2.1 `seed.sh` and `common.sh`: `PUBLIC_SET` (refused with `CORPUS`, `CORPUS_DIR` or a `PACK` other than `all`), prepare first, refuse a stack holding any live document outside the set (packs included) before ingesting, personas and service accounts, no packs, `demo/.corpus/.seeded` removed, one ingest of `docs/` as `public` with extraction forced off, then the count check (documents classified `public` equal the tree's, no entity under the prefix with another classification) (D3)
- [x] 2.2 `Makefile`: `PUBLIC_SET` on `demo-seed`; `bench-public` and `bench-public-report`
- [x] 2.3 `scripts/check-bench-workflows.py`: `bench-public`, `bench-public-report`, `public_sets.py`, and `PUBLIC_SET` with `demo-seed`, in an `env:` block, with `export` or through `$GITHUB_ENV`; its tests (D11)

## 3. Harness hooks (Juniper Bay unchanged)

- [x] 3.1 `Runner.instruction`, defaulting to `SHARED_INSTRUCTION`; a test that a Juniper Bay conversation's first system block is unchanged (D4, D10)
- [x] 3.2 `Question.a1_divisions` and `question_divisions` honouring it; tests (D4)
- [x] 3.3 The dataset prefix as a parameter of `fragment_doc`, `unique_docs` and `recall`, defaulting to the corpus's; tests (D5)
- [x] 3.4 `check_oidc` and `probe_oidc` split out of the access-control check and probe; existing tests still pass (D9)
- [x] 3.5 `LiveStack.dirty` takes an optional path list (default the harness's `CLEAN_PATHS`), so public runs add `demo/public-sets.json` and `demo/scripts/public_sets.py` and Juniper Bay's check is unchanged (D9)

## 4. Public runs

- [x] 4.1 `public.py`: resolve a prepared set (verified and intact, or refuse), load MultiHop-RAG as a `Dataset` (categories as divisions, `expect` from the gold answer, `a1_divisions` for null questions), load FiQA queries and judgements, the expected universe, the stratified seeded sample (D2, D4, D6)
- [x] 4.2 `public_scoring.py`: the polar and phrase rules, null abstention, the paper's word-overlap metric, nDCG@k and recall@k; tests with hand-computed values, including every scenario in the spec (D5, D7)
- [x] 4.3 `public_run.py`: the public preflight (universe: exactly the set, no pack; sign-in, retrieval probe on the first answerable question or first query, the public clean-tree paths, the `BENCH_UNPINNED` waiver), the MultiHop-RAG start (plan with the public kinds, cost gate, model setup, `demo-reader`'s secret, manifest, copied inputs, resume checks) over the harness's `Runner`, and the FiQA retrieval loop (no keys, no model setup, no cost gate; `MODELS=`, `SAMPLE=` and other arms refused; A2 and A3 with `top_k` 200 and a 1,000,000-token budget; outages missing; `RETRY_MISSING`) (D3, D7, D9)
- [x] 4.4 `bench/config.yaml` `public:` section (sample seed, per-type size, MultiHop-RAG A1 planning value) and the CLI's `public-run` and `public-report`; tests that no public path reads `bench/hypotheses.yaml` or the ledger
- [x] 4.5 End-to-end tests against the harness's fake stack and models: a MultiHop-RAG run with every default arm and a FiQA run, then their scorecards; the universe and retrieval preflight failures; a resumed run refusing a changed sample

## 5. Scorecards

- [x] 5.1 `public_report.py`: MultiHop-RAG rows through the harness's `aggregate` and `comparisons` (entitled accuracy by type, null abstention, the paper's metric, A1's evidence-in-context rate and its oracle-routing label, confidential fragments shown per arm, citations of any evidence article, first-evidence and all-evidence recall, tokens and cost per correct answer from the run folder's prices, missing, clusters and design effect, flips, Manski bounds), with the 5% rule withholding paired differences; planned conversations and queries with no record scored as missing (`not_run`) from the manifest's plan; FiQA means with bootstrap intervals and A3 − A2 paired, pack fragments never relevant, the 200-fragment depth stated; the set's licence and attribution in the header; `BASELINE` with the comparability check (per task, `limit` included, model digests stripped); offline verification (copied inputs' hashes, tree hash, public scorer version); byte-identical re-scoring; no ledger write (D5, D8, D9)

## 6. Docs

- [x] 6.1 `docs/BENCHMARK.md`: a "Public datasets" section following `docs/STYLE.md` (what each set measures, licences, one set per stack, seeding, running, cost and time, reading the public scorecard, what it can't show); `make check-docs`
- [x] 6.2 `docs/DEMO.md`: seeding a public set, pointing to the benchmark page
- [x] 6.3 `THIRD_PARTY_NOTICES.md`: the two datasets, downloaded at run time and not distributed, with their licences and attribution
- [x] 6.4 `CHANGELOG.md` entry

## 7. Offline checks

- [x] 7.1 `make lint typecheck test-bench test-scripts check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows secrets-scan` and `openspec validate add-public-benchmarks --strict`, all green (2026-12-10: 830 bench and 434 script tests pass; `secrets-scan` scans no commits from a git worktree, so the diff was checked with the secret patterns from AGENTS.md instead, and CI's `static` job runs gitleaks)

## 8. Live, paid and owner tasks

- [ ] 8.1 **Owner: FiQA's licence** (design, Open questions 1): decide whether FiQA scores may be published under the organisers' non-commercial terms; record the decision in the design
- [ ] 8.2 **Statistician** (design D8): decide on confirmatory public hypotheses, a public keep-rule guard, MultiHop-RAG's clustering and the sample size; any change lands in a later change's pre-registration, not here
- [ ] 8.3 **Not before the harness's open question 2 (gemma ignores `format`) is decided and implemented.** On a fresh stack: `make down-v && make demo-up && make demo-seed PUBLIC_SET=multihop-rag`, then a slice, `make bench-public SET=multihop-rag SAMPLE=5 RUNS=1` and `make bench-public-report RUN=<run-id>`: no `unparseable` A0 or A1 answers, the preflight passes, and the per-conversation times and cost are within the estimate
- [ ] 8.4 Full MultiHop-RAG run: `BENCH_MAX_USD=75 make bench-public SET=multihop-rag`, then `make bench-public-report RUN=<run-id>`; `make bench-public SET=multihop-rag RESUME=<run-id> RETRY_MISSING=1` once for transient failures if needed
- [ ] 8.5 FiQA, after 8.1 allows running it: on a fresh stack, `BENCH_ACCEPT_LICENCE=fiqa make demo-seed PUBLIC_SET=fiqa` (record the seed time in `docs/BENCHMARK.md`), then `make bench-public SET=fiqa` and `make bench-public-report RUN=<run-id>`
- [ ] 8.6 Re-seed the owner's Juniper Bay stack afterwards: `make down-v && make demo-up && make demo-seed CORPUS=juniper-bay@<version>`
- [ ] 8.7 Commit the MultiHop-RAG scorecard (and FiQA's, if 8.1 allows) under `bench/scorecards/public/`; run folders stay local (design, Open questions 2)
- [ ] 8.8 `make demo-smoke`, `make smoke` and `make e2e` on the live stack (this change touches no service; `demo-smoke` exercises the seed script's default path)

## 9. Ship

- [ ] 9.1 Commit, push, open the pull request
- [ ] 9.2 After merge, and after `add-benchmark-harness` is archived (this change's delta adds to its `benchmark` spec): replace the three "Juniper Bay … only" requirements with a `MODIFIED` block for each requirement they name, and for Citation normalisation's citation-rate sentence, each opening "For a Juniper Bay run (`run_type` `scored` or `calibration`)" (design D12); `openspec validate add-public-benchmarks --strict`
- [ ] 9.3 `openspec archive add-public-benchmarks`, and delete the roadmap item in the same pull request
