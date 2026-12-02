## 0. Roadmap

- [x] 0.1 Set `add-benchmark-harness` in `ROADMAP.md` to `proposed`, with Owner, and add the `expect` block on existing questions to its Scope (proposal, Impact)
- [ ] 0.2 On approval, set it to `in-progress`
- [ ] 0.3 Confirm `add-demo-corpus` has shipped, including its `v1.0.0` corpus release, before 2.5

## 1. Package and plumbing

- [ ] 1.1 Add `bench/` as uv workspace member `opencg-bench` (`anthropic`, `mcp`, `httpx`, `pyyaml`); check `uv.lock` and the dependency-review job; no service image changes
- [ ] 1.2 Config: `bench/config.yaml` (arms, tool-call limit, `top_k`, token budget, concurrency, cost threshold) and `bench/prices.yaml` (source and date per row)
- [ ] 1.3 Identities: tokens for `opencg-demo-<division>` and `opencg-demo-reader` through `demo/scripts/client-token.sh`, refreshed, never logged
- [ ] 1.4 Results store: JSON Lines per conversation keyed by (question, identity, arm, model, run); run manifest with git SHA, config hash, corpus version and checksum, model settings; resume skips finished keys
- [ ] 1.5 `make bench ARMS=… MODELS=… RUNS=… KINDS=… LIMIT=… RESUME=…` and `make bench-report RUN=…`; add `bench/results/` to `.gitignore`; `make test-bench` joins `make test`

## 2. Dataset and corpus additions

- [ ] 2.1 Dataset interface (D2) and the Juniper Bay dataset: questions, identities, leak terms through `demo/scripts/leakterms.py`, pinned-version and entity-count checks, refusal of incomplete question sets
- [ ] 2.2 Corpus repository: generate `expect` from every answer's numbers, review by hand, write `phrases` for the 18 answers without numbers; set `kind: lookup` where missing; extend `checks/check.py`
- [ ] 2.3 Corpus repository: about 60 unanswerable questions with `near_doc`, and a check that no expected value appears in the corpus
- [ ] 2.4 Corpus repository: about 40 superseded document versions (`superseded_by` / `supersedes`), their supersession questions with `superseded_values`, and superseded confidential values registered as facts; about 40 synonym and codename questions; about 30 multi-document questions with three or more `support_docs`
- [ ] 2.5 Tag corpus `v1.1.0` after owner approval; pin it in `demo/corpora.json`; reseed and confirm `make demo-corpus-smoke` reports no leaks

## 3. Agent loop and arms

- [ ] 3.1 One agent loop (D4): system prompt, tool-call limit, structured final answer with the `submit_answer` fallback, missing reasons; Opus 5.5 through the Anthropic SDK (effort `medium`, adaptive thinking) and gemma4:31b through Ollama Cloud
- [ ] 3.2 A0 closed book, asked once per question
- [ ] 3.3 A1 long context: the identity's entitled documents of the question's divisions in fixed order, context-window fit by whole documents, in-context flags, prompt-cache breakpoint and division-ordered scheduling
- [ ] 3.4 A2 plain RAG: Ollama query embedding, Qdrant top-k over the corpus chunks, openCG's token budget, fragments rendered like openCG's
- [ ] 3.5 A2b: A2 with the classification payload filter for the identity
- [ ] 3.6 A3: MCP client over streamable HTTP with the identity's token, tool list and results passed through, correlation IDs captured
- [ ] 3.7 Labelled A4-onward arms: A3 plus the stack SHA and config hash
- [ ] 3.8 Recorded-response unit tests for both models: tool calls, final answers, refusals, unparseable output, turn limit

## 4. Scorers

- [ ] 4.1 Answer normalisation and value extraction, with tests for unit variants, near misses, ranges and abstentions (D6)
- [ ] 4.2 Outcomes per kind and identity: `correct`, `abstained`, `stale`, `wrong`, `missing`
- [ ] 4.3 Leak scorer: answer and context leaks, entitled domains excluded (D7)
- [ ] 4.4 Citations; recall@5/10/20 from fragments; candidate recall from the audit row by correlation ID (read-only Postgres, one function with a test); supporting-document recall (D8)
- [ ] 4.5 Tokens, cost and latency per conversation and per correct answer (D9)
- [ ] 4.6 Flag lookups that state more than three numbers not in `expect`

## 5. Statistics and report

- [ ] 5.1 Bootstrap intervals (fixed seed), McNemar's exact test, flipped questions, noise floor (D10)
- [ ] 5.2 Missing-output rule (D11)
- [ ] 5.3 Hypotheses check from git, and the keep rule for A4-onward rows (D12)
- [ ] 5.4 Sanity checks (D14) and `--strict`
- [ ] 5.5 `scorecard.md` and `scorecard.json` (D15); a test that re-scoring fixed results is byte-identical

## 6. Pre-registration

- [ ] 6.1 Write `bench/hypotheses.yaml` from the band targets and the expected arm order; commit it alone, before any scored run

## 7. Baseline

- [ ] 7.1 Dry run on `LIMIT=20` per kind for every arm and both models; check costs against the estimate
- [ ] 7.2 Owner approves the baseline budget
- [ ] 7.3 Full baseline: A0, A1, A2, A2b and A3, both models, three runs; resume any missing once
- [ ] 7.4 Hand-review 50 `wrong` outcomes per arm on Opus; fix the scorer or `expect` (a corpus patch release if needed); re-score; report the review in the pull request
- [ ] 7.5 Commit `bench/scorecards/<date>-baseline.md` and `.json`; attach the raw results archive and its checksum to an openCG release

## 8. Docs

- [ ] 8.1 `docs/BENCHMARK.md`: what it measures, the arms, how scoring works without a judge, how to run a slice and a full sweep, cost and time, how to read the scorecard, the keep rule for later changes, a nightly-sized slice; a row in the README Documentation table; `make check-docs`
- [ ] 8.2 `docs/DEMO.md`: point from the corpus section to the benchmark
- [ ] 8.3 `CHANGELOG.md` entry

## 9. Verify and ship

- [ ] 9.1 `make ci-static`, `make test`, `make smoke` and `make e2e` are green; no CI job runs the benchmark
- [ ] 9.2 `openspec validate add-benchmark-harness --strict`; commit, push, open the pull request with the baseline scorecard
- [ ] 9.3 After merge: `openspec archive add-benchmark-harness`, and delete the roadmap item in the same pull request
