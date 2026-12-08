The phases run in this order: owner decisions and the seed; harness build; corpus authoring; calibration on the development slice; locking the scorer and tagging `v1.1.0`; statistical review and pre-registration on `main`; baseline; publication.

## 0. Roadmap and owner decisions

- [x] 0.1 Set `add-benchmark-harness` in `ROADMAP.md` to `proposed`, with Owner; edit its Scope for the `expect` block, who asks what, the two leak matchers, and the nightly slice (proposal, Deviations)
- [x] 0.2 On approval, set it to `in-progress`; record the owner's decisions (design, Owner decisions: corpus option (a), A1 summary wording, budget, split, nightly, stub tools, effort, H6, statistician review)
- [ ] 0.3 Confirm `add-demo-corpus` has shipped, including its `v1.0.0` corpus release
- [x] 0.4 Fix the split seed and record it, before any calibration run
- [x] 0.5 Record the owner's decisions of 2026-12-07 (design, Owner decisions 11–14): gemma4:31b only in the pre-registered plan, with the recomputed Holm family, margins, counts and cost; what the benchmark can and can't claim; edit this item's Problem and Scope in `ROADMAP.md`, and add `add-frontier-model-benchmark` (Later, `ready`); a reference re-run only for a stale reference row; keep decisions as built; `httpx2` as a direct dependency

## 1. Package, plumbing and CI

- [ ] 1.1 Create `bench/` as a standalone uv project `opencg-bench` with its own `uv.lock` (`anthropic`, `mcp`, `httpx`, `httpx2`, `psycopg[binary]`, `pyyaml`; development group `pytest`, `pytest-asyncio`, `respx`); add `bench` to `[tool.uv.workspace] exclude`; exclude `bench/` in `.dockerignore`; confirm the root `uv.lock` is unchanged and the pipeline and ingestion images still build
- [x] 1.2 `make test-bench` (`uv run --project bench --frozen pytest`), kept out of `make test`; add `uv sync --project bench --frozen` and `make test-bench` as their own steps in the CI `static` job
- [x] 1.3 `scripts/check-bench-workflows.py` and `make check-bench-workflows`: fail when a workflow runs `make bench`, `bench-report`, `demo-corpus-smoke`, or `demo-seed` with `CORPUS=` or `CORPUS_DIR=`; pass `make demo-smoke`; tests in `scripts/tests/`; add it as its own step in the `static` job and to `make ci-static`
- [x] 1.4 Config: `bench/config.yaml` (arms, call limit, concurrency, cost threshold, the models and the pre-registered `plan_models`, gemma only) and `bench/prices.yaml` (source, date, cache-write per TTL, input-length tiers; Opus 5.5, and gemma4:31b at Ollama Cloud's published rates with a subscription footnote); host URLs from the `OPENCG__*__HOST_PORT` settings
- [x] 1.5 Identities: division-to-account map from `demo/personas.json`; entitled account per question (D5); secrets read once at start, serially, through `kcadm`, kept in memory; tokens from Keycloak's token endpoint by client credentials over `httpx`, cached per account until 30 seconds before expiry, one refresh per account at a time; never logged or stored. Unit tests with `respx`: concurrent workers share one refresh, no secret or token in results or logs, and an internal answer with confidential support
- [x] 1.6 Results store and manifest: JSON Lines per conversation with every tool call; git SHA, run start, clean-tree flag, configuration hash (effective `docker compose config`, redacted), corpus and pack state, question-set hash, slice and run type, model settings, response model IDs and digests, scorer version, `hypotheses_commit`; copies of `hypotheses.yaml`, `prices.yaml`, `config.yaml`, `leakterms.py` and `personas.json` with hashes
- [x] 1.7 `make bench ARMS=… MODELS=… RUNS=… KINDS=… SLICE=… LIMIT=… RESUME=… RETRY_MISSING=…` and `make bench-report RUN=… [BASELINE=…] [KEEP=… [KEEP_TARGET=…]] [REFRESH_REFERENCE=1] [STRICT=1] [REPRODUCE=1]` and `make bench-target ARM=… TARGET=…`; `bench/results/` in `.gitignore`
- [x] 1.8 Preflight (D2) with unit tests on fixtures: document universe by (source URI, classification, content hash) for corpus and packs; no stray live documents; question-set validation, including one division per question and kind minimums; the OIDC probe with its positive control; the clean-tree check; the cost gate; calibration versus scored run types

## 2. Dataset

- [x] 2.1 Dataset interface (D2) and the Juniper Bay dataset: questions, set membership and accounts (D5), leak facts, the per-question split, refusal of ill-shaped `expect` blocks
- [x] 2.2 `demo/scripts/leakterms.py`: add the fact's `source` document to `LeakTerm`; update its tests
- [x] 2.3 `demo/scripts/corpus.py` `cmd_smoke`: keep the reader leak check on every question; leave questions without `answer_doc` out of the hit rate, with overall and per-division denominators counting only questions that have one (guard zero); unit test in `scripts/tests/test_demo_corpus.py` (the `demo-corpus` delta)

## 3. Agent loop and arms

- [ ] 3.1 Probe Ollama Cloud for gemma4:31b: `/api/show` (context window, digest), whether `num_ctx` is honoured, default thinking tokens, tool calling and `format`; record the findings in the pull request
  - **Probe run 2026-12-08** through the approved route (`https://ollama.com` with the chat API key; 12 calls; about 166,000 input and 131 output tokens; about US$0.023 at the published per-token rates). Not ticked: `format` doesn't work, so the probe stopped before the one-question harness run.
  - **`/api/show`:** context window 262,144 tokens (`gemma4.context_length`); no `digest`, `remote_host` or `remote_model`; capabilities completion, thinking, tools and vision; BF16, about 32.7 billion parameters. Drift checks for gemma rest on the reply's `model` field and the 30-day rule (D12, D15).
  - **Reply identity and usage:** the reply's `model` reads `gemma4:31b` (the tag, no snapshot). Usage comes back as `prompt_eval_count` and `eval_count`, plus a `prompt_eval_cached_count` the harness doesn't read yet (0 or absent in these calls; gemma's cached input costs the same as uncached).
  - **`num_ctx` is ignored:** a 4,127-token prompt was evaluated whole at `num_ctx` 256 and at 8,192. It is harmless for A1, which already sends the full window: a 156,939-token prompt came back whole (a code word at its start was recalled), in 7.3 seconds.
  - **Thinking:** none by default. No `thinking` text and the same token counts with and without `think: false`.
  - **Tool calling works:** with `search_knowledge` and `submit_answer` offered, gemma called `search_knowledge` with a sensible query; it did the same with tools and `format` together.
  - **`format` is ignored, which breaks D4 for A0 and A1:** with the answer schema, with `format: "json"`, and with `think: false`, gemma answered in plain text ("The capital of Canada is Ottawa."). Only an explicit instruction in the prompt produced the JSON object, inside a fenced block (which `parse_answer_text` accepts). With today's shared instruction every gemma A0 and A1 answer would be missing as unparseable. The retrieval arms are unaffected: they end with the `submit_answer` tool (`retrieval_final_answer: tool`). Decision for the owner: open question 2 in the design.
  - **Time:** 0.3–0.5 seconds per short call, 7.3 seconds for the 157,000-token prompt. Time per conversation is unmeasured until the harness run.
  - **Stack and secrets:** the harness's endpoints matched the running demo stack (Postgres on 5433), and both probe personas' client secrets were readable through `client-secret.sh` (checked as present only). Nothing on the stack was changed.
- [x] 3.2 One agent loop (D4): the shared instruction, A1's document block, structured final answer (schema only for A0 and A1; `submit_answer` fallback for retrieval arms), the call limit with parallel-call handling and one final turn without retrieval tools, missing reasons; Opus 5.5 (effort `medium`) and gemma4:31b with `num_ctx` set
- [x] 3.3 A0 closed book, asked once per question and scored in each set the question belongs to
- [x] 3.4 A1: divisions of `answer_doc`, `support_docs` and `near_doc`; readable corpus and pack documents; `Document ID` headers; round-robin interleave; skip-and-continue fit; small-window rule; in-context records; cache breakpoints; division-ordered scheduling. Unit tests for even truncation, the small-window case and pack inclusion
- [x] 3.5 A2: `retrieve_for_context`'s schema, read live from `tools/list` at start and recorded, and the build's run-time behaviour (bounds not enforced, out-of-bounds counted; `filters` ignored when open, validated and applied when closed, an unknown key a tool error); A3's usage read from the result's `_meta` or its text; dense search over every collection with openCG's overfetch; liveness check; skip-and-continue trimming with `tokens_per_char` from `opencg.yaml`; `ContextFragment` fields. Unit tests for liveness and trimming
- [x] 3.6 A2b: A2 with the classification payload filter
- [x] 3.7 A3: MCP client over streamable HTTP with the identity's token; reversible tool-name mapping with a collision check; results passed through; after each call, resolve `candidate_ids` to document IDs (join on `opencg.entity.source_uri`, read-only) and store them. Unit tests for the name round trip and the resolver
- [x] 3.8 Labelled A4-onward arms: A3 plus the stack's git SHA and configuration hash
- [x] 3.9 Recorded-response unit tests for both model clients (gemma4:31b, and Opus 5.5 outside the plan): mapped tool names, final answers, refusals, unparseable output, parallel calls crossing the limit, the final turn, `submit_answer` outside the limit; and a test that every Opus 5.5 request the harness builds carries no `fallbacks` parameter or fallback beta and that a `refusal` stop is recorded as missing with no other model called

## 4. Scorers

- [x] 4.1 Strict answer normalisation (D6): scale words and `k`; number words (anywhere since scorer 2, "one" only before a unit or scale word); list markers and dates ignored; three percentage units; bare-number rules; phrases (on word boundaries since scorer 2); tests for each, including near misses and negated phrases (accepted miss)
- [x] 4.2 Outcomes by precedence; right per set; reader partition; unanswerable sub-reasons
- [x] 4.3 Leak scorer (D7): context leaks by unentitled classification (corpus or pack) and by literal terms in corpus content only (corpus documents in A1, fragments sourced under `git://opencg-corpus-`) and in tool output with no source; tests that a pack fragment's leak term is neither a context leak nor a shown fact, the same text in a corpus fragment is, and a confidential pack fragment counts; shown facts; answer leaks literal and lenient; secondary scan; tests for a confidential chunk with no term, a term in a graph description, reformatted figures and off-target chunks
- [x] 4.4 Citation normalisation (chunk and symbol titles, paths, URIs, catalogue titles) with tests; corpus IDs matched only from `git://opencg-corpus-` sources, pack documents keeping their ranks, and the pack-ranked-first rate, with a test for a pack file whose name equals a corpus ID; first retrieval call; recall at 1, 3 and 5; conversation recall; candidate recall; zero for no retrieval call; not applicable for A0 and A1
- [x] 4.5 Tokens (answering model, cached and missing included), retrieval tokens, cost (charged and uncached list price) and latency per correct entitled answer, "n/a" at zero
- [x] 4.6 Scattershot flag for lookup, synonym, supersession and multi-document answers
- [x] 4.7 Scorer 2, the corpus review's seven rules (decided by the owner, 2026-12-08; D5, D6, D7): percentage points only as "percentage points" or "pp", a bare "points" a count unit; seconds as a time unit (and banking, trading, working and hyphenated day counts); number words anywhere except "one"; `superseded_phrases`; phrases on word boundaries; a reader-set phrase discloses only when confidential on its own; a reader-set value with a unit discloses only with its unit. Positive and negative tests for each; the corpus question set validated and every reference answer checked (task 6.4)

## 5. Statistics and report

- [x] 5.1 Clusters by answering document (`near_doc` for unanswerable, a superseded document with its successor; review R3); cluster percentile bootstrap for intervals; paired one-sided t-tests with a cluster-robust variance, G − 1 degrees of freedom, inclusive nulls and the zero-variance rule; G and the design effect per gated subset on the scorecard; exact binomial with Clopper–Pearson for H4; McNemar as description; unit tests on fixed data with known answers (D16 S2–S3)
- [x] 5.2 Missing-output rule per gated subset and the Manski bound in the stated direction (D16 S7); tests
- [x] 5.3 H1 and H6 on the plan's model with Holm at m = 3 (H1's two tests and H6's one; withheld tests at p = 1; H6's δ_R read from the run folder's `hypotheses.yaml`); H2, H4 and H5 descriptive; H3 deterministic; tests (D16 S4)
- [x] 5.4 Keep rule on every plan model (gain test at α = 0.01, guards at 0.05; review R2; the target metric recorded in the ledger before the run and checked by `bench-report`; review R4), the margin table, the reference row from the ledger, the 30-day and model-ID rule, a re-run replacing only a stale reference row (`REFRESH_REFERENCE=1`, the reason in the ledger); tests, including a plan model that didn't run, a stale reference row and a fresh one that can't be replaced (D12, D16 S5)
- [x] 5.5 Pre-registration at run start (resolve from `origin/main`) and offline verification from the run folder; refusal of a publishable re-score with a changed leak matcher, personas file or scorer version; tests with a temporary git repository (D11)
- [x] 5.6 Sanity checks with thresholds and `STRICT=1` (D14)
- [x] 5.7 `BASELINE=` comparisons filtered to the run's slice, with the comparability check (D15)
- [x] 5.8 `scorecard.md` and `scorecard.json`; idempotent ledger entries, none when `REPRODUCE=1`; a test that reproducing fixed results is byte-identical
- [x] 5.9 The pre-registered model set: gemma only by default; `ANTHROPIC_API_KEY` only when an Anthropic model is selected; a run with a model outside the plan unpublishable, confirming nothing, keeping nothing and never the reference row; tests

## 6. Corpus authoring (Intelliware/juniper-bay-corpus)

- [ ] 6.1 Generate `expect.values` from every answer's numbers; review all 345 by hand; add `phrases` wherever a key fact isn't a number; set `kind: lookup` where missing; tag `fictional`; extend `checks/check.py` for `expect` shape per kind, one division per question, and a `source` on every confidential fact
- [ ] 6.2 Unanswerable questions (at least 100) with `near_doc` and `expect: {abstain: true, absent_terms}`; check `absent_terms` appear in `near_doc`; a second reviewer confirms each has no answer
- [ ] 6.3 Superseded document versions (both live; `superseded_by` and `supersedes` in front matter) and their supersession questions, worded for the current value, with `superseded_values`; superseded confidential values registered as facts; synonym and codename questions; multi-document questions; about 48 new calculation questions, for at least 100, each combining a methodology with its confidential parameter schedule
- [ ] 6.4 Change the corpus keys that worked around scorer 1 (found 2026-12-08 on `benchmark-questions`, 618 questions; validated with no problems; with these changes all 516 answerable reference answers score correct under scorer 2, without them 11 don't):
  - **Values keyed without a unit while the answer says seconds** (must change; their reference answers are wrong under scorer 2): `digital-a-03`, `synonym-technology-02`, `-06`, `-14`, `technology-systems-a-02`, `-a-06`, `-a-08`, `-b-09`, `-c-03`, `-c-07`: set `unit: seconds`.
  - **Phrases broken by word boundaries** (must change): `sops-hr-tech-corp-10` (add "removes", "removed" beside "remove"); `sops-cwi-10` (add "07:30" beside "7:30"); `sops-pmt-10` (add "market movement" beside "market move"); `supersession-capital-markets-04` (add "3.2 pips" beside "3.2 pip").
  - **Phrases standing in for a number scorer 1 couldn't read** (should change to values): `calculation-retail-05` ("3,700 points" to `{value: 3700, unit: points}`); `methods-retail-10` ("80% in 30 seconds" and its variants to `{80, %}` and `{30, seconds}`); `synonym-technology-25` ("8 seconds", "eight seconds" to `{8, seconds}`); `technology-systems-b-02` ("10 seconds", "ten seconds" to `{10, seconds}`).
  - **Number-word phrases that can now be values** (optional): `sops-cwi-09` ("five banking days" to `{5, days}`), `sops-pmt-09` ("two business day" to `{2, days}`), `sops-pmt-05` ("four or more mule indicators"), `sops-pmt-06` ("three identifiers"), `sops-hr-tech-corp-03` ("three notices"), `technology-a-05` ("eight critical"). Keep `technology-systems-c-12`'s "tier three", a label, as a phrase.
  - **A leak term for a phrase-only confidential answer** (should add): `corporate-strategy-a-01` answers "Q3 FY2027", which a public document also states, so the phrase no longer discloses on its own; give its fact a "Q3 FY2027" leak term.
  - **No change, for review:** reader-set phrases that open documents also state no longer disclose on their own (role titles in `payments-a-03`, `calculation-wealth-03`, `methods-retail-09`, `sops-hr-tech-corp-03` and `-07`; programme names in the six `multi-hop-*-03` questions; "Equities" in `capital-markets-a-11`; "one-notch" in `risk-committees-a-01`, which a leak term already covers). `sops-hr-tech-corp-07`'s reference answer is only role titles, so its reader set can be disclosed only by a leak.

## 7. Calibration and the corpus tag

- [ ] 7.1 Calibration runs from the local checkout (`CORPUS_DIR`, `BENCH_UNPINNED=1`, `SLICE=dev`, `LIMIT=20` per kind), every arm on gemma4:31b; check costs and the per-conversation times in D9 against the estimate, and the A0 `fictional` threshold
- [ ] 7.2 Two-sided calibration audit on gemma4:31b: 40 right and 40 not-right outcomes, stratified by kind, plus every `mixed`, counting negated phrases and bare-number matches; fix the scorer or `expect` in the corpus; report the audit in the pull request, with A3's development-slice reader withheld rate: below 60%, revisit δ_R with the owner before 8.2 (review R1)
- [ ] 7.3 Owner confirms or changes the `mixed` decision (not right by default) from the audit
- [ ] 7.4 Lock the scorer version (scorer 2 since 2026-12-08)
- [ ] 7.5 Tag corpus `v1.1.0`; pin its published asset's checksum in `demo/corpora.json` (on top of the v1.0.0 pin fixed in `add-demo-corpus`); reseed once (12–14 minutes or a little more) and confirm `make demo-corpus-smoke` reports no leaks

## 8. Statistical review and pre-registration

- [ ] 8.1 **Gate: human statistician review.** A statistician reviews D16 (the tests, the H1 and H6 confirmatory family on gemma4:31b with Holm m = 3, the margins, the one-model keep rule and its gain test's α, and the planning values) and sets H6's δ_R and the reader-set sample size, starting from the recommended 25 points. Any changes land in this change's design and spec first. **Nothing that depends on the hypotheses runs before this task is ticked:** not 8.2 or 8.3, and no scored run (any run that includes evaluation questions), baseline (9.2) or margin check (9.3). Calibration runs on the development slice (7.1) are allowed before it.
  - AI statistical review done 2026-12-07 at the owner's request (`statistical-review.md`), with its recommendations applied. Decided by the owner, 2026-12-08: it is the starting point for the human statistician's review, not a replacement. Its changes to D16, the spec and the hypotheses template still need the human sign-off; this task stays open until then.
- [ ] 8.2 After 8.1: generate the evaluation IDs from the seed and the pinned corpus; write `bench/hypotheses.yaml` (seed, evaluation IDs, kind minimums, the confirmatory family of H1's two tests and H6's one on gemma4:31b with Holm m = 3, H6's δ_R (25 points) and its reader-set sample size (every reader-set evaluation question, at least 220, else re-plan H6), descriptive H2–H5, the keep-rule table, margins and planning σ_d); land it on `main` in its own pull request
- [ ] 8.3 Rebase the harness branch onto `main`, so `hypotheses_commit` is an ancestor of every scored run

## 9. Baseline and publication

- [x] 9.1 Owner approves the baseline budget: up to US$1,500 on Opus (approved 2026-12-02), with 16 conversations in parallel if rate limits allow; since 2026-12-07 the baseline runs on gemma4:31b only, estimated at about US$101 at Ollama Cloud's per-token rates, with `BENCH_MAX_USD=150` (decided 2026-12-08)
- [ ] 9.2 Full baseline on the pinned `v1.1.0`, `SLICE=all`: A0, A1, A2, A2b and A3, gemma4:31b, three runs, with `BENCH_MAX_USD=150`; `RETRY_MISSING=1` once for transient failures if needed
- [ ] 9.3 Estimate σ̂_d from A3's runs per gated metric, and each subset's design effect (D16 S6, review R3, C1, C2); read the scorecard's margin check, and land any margin it raises on `main` before any A4 run
- [ ] 9.4 Commit `bench/scorecards/<date>-baseline.md` and `.json` and the ledger entry (the baseline's A3 as the first reference row); attach the raw results archive and its checksum to an openCG release; reproduce it offline on a clean checkout and confirm it matches

## 10. Docs

- [x] 10.1 `docs/BENCHMARK.md`, following `docs/STYLE.md` (plain words, no change names): what it measures, the arms, the three question sets, scoring without a judge, running a slice and a full sweep, cost and time, reading the scorecard, the evaluation set and keep rule, a nightly-sized slice, seed time (12–14 minutes per corpus load, re-seed without `CORPUS` unless the corpus changed, pointing to `docs/DEMO.md` §7) and the shared pack and corpus index; a row in the README Documentation table; `make check-docs`
- [x] 10.2 `docs/DEMO.md`: point from the corpus section to the benchmark
- [ ] 10.3 `CHANGELOG.md` entry

## 11. Verify and ship

- [ ] 11.1 `make ci-static`, `make test`, `make test-bench`, `make smoke` and `make e2e` are green; the `static` job runs the bench tests and the workflow check; service images build unchanged
- [ ] 11.2 `openspec validate add-benchmark-harness --strict`; commit, push, open the pull request with the baseline scorecard
- [ ] 11.3 After merge, and after `add-demo-corpus` is archived (the `demo-corpus` delta needs its spec): `openspec archive add-benchmark-harness`, and delete the roadmap item in the same pull request
