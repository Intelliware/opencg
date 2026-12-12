## ADDED Requirements

### Requirement: Public sets are pinned and downloaded by script

Each public dataset SHALL be pinned in `demo/public-sets.json` by version, with the URL and SHA-256 of every source file, its licence, a link to the licence's source and its attribution. The repository MUST NOT contain the datasets' documents or questions. `demo/scripts/public_sets.py prepare` SHALL download a pinned version, refuse it when any file's SHA-256 differs from the pin, and refuse a set whose pin requires a licence acknowledgement unless the operator has given it.

#### Scenario: Checksum mismatch

- **WHEN** a downloaded MultiHop-RAG file's SHA-256 differs from its pin
- **THEN** `prepare` exits non-zero, deletes the download and leaves no prepared tree

#### Scenario: Unknown version

- **WHEN** the operator asks for `multihop-rag@<version>` and that version isn't pinned
- **THEN** `prepare` exits non-zero and lists the pinned versions

#### Scenario: FiQA without the acknowledgement

- **WHEN** the operator prepares `fiqa` without `BENCH_ACCEPT_LICENCE=fiqa`
- **THEN** `prepare` prints the organisers' non-commercial terms and exits non-zero before downloading anything

#### Scenario: Nothing vendored

- **WHEN** the repository is searched for MultiHop-RAG articles or FiQA passages
- **THEN** none is found outside the gitignored `demo/.corpus/`

### Requirement: Deterministic conversion

`prepare` SHALL convert a verified download into one Markdown file per document and one question file, deterministically, and record the tree's hash. A MultiHop-RAG document MUST start with its title as a heading followed by its source, author, published date, category and URL, then its body. A FiQA document MUST hold the passage text and be named by its BEIR document ID.

#### Scenario: Same download, same tree

- **WHEN** the same pinned files are converted twice
- **THEN** both trees have the same tree hash

#### Scenario: Metadata in the text

- **WHEN** a MultiHop-RAG article is converted
- **THEN** its Markdown file states its source and published date before the body, so retrieval and the model can see them

### Requirement: Safe archive reading

`prepare` SHALL read an archive's members by name without extracting them, and MUST refuse a FiQA passage ID that isn't a plain file name (letters, digits, `.`, `_` and `-`, not starting with a dot) or that repeats.

#### Scenario: Path in an ID

- **WHEN** a passage's ID is `../x`
- **THEN** `prepare` exits non-zero and writes nothing outside its work folder

#### Scenario: Repeated ID

- **WHEN** two passages share an ID
- **THEN** `prepare` exits non-zero and publishes no tree

### Requirement: Files the connector would skip

`prepare` MUST refuse, naming it, a converted file over 1,000,000 bytes, the git connector's cap, before publishing the tree.

#### Scenario: Oversized article

- **WHEN** a converted MultiHop-RAG article is over 1,000,000 bytes
- **THEN** `prepare` exits non-zero, names the file and publishes no tree

### Requirement: Edited prepared trees are rebuilt

A prepared tree whose files changed since its hash was recorded MUST be rebuilt from a fresh download, verified again against its pins.

#### Scenario: Edited prepared file

- **WHEN** a file under a prepared tree is edited and `prepare` runs again
- **THEN** the tree is rebuilt, and its tree hash is the original one

### Requirement: Empty passages

A FiQA passage with no text, or only whitespace, SHALL be left out of the converted tree, the number left out SHALL be recorded in the question file, and a judgement pointing at one SHALL be kept, so it counts as a miss for every arm.

#### Scenario: Empty passage

- **WHEN** a FiQA passage has no text and a test query judges it relevant
- **THEN** no file is written for it, the question file records one passage left out, and that query's judgement still lists it

### Requirement: Seeding a public set

`make demo-seed PUBLIC_SET=<name>[@<version>]` SHALL prepare the set, set up the demo personas and service accounts, and ingest the set's documents in one run with classification `public` and knowledge-graph text extraction off, without ingesting any showcase pack. It MUST refuse `PUBLIC_SET` combined with `CORPUS`, `CORPUS_DIR` or a `PACK` other than `all`, and MUST refuse, before ingesting, a stack holding any live document outside the set's prefix.

#### Scenario: Extraction is off

- **WHEN** a public set is seeded on a stack whose chat key is set
- **THEN** ingestion runs with text extraction disabled, so no chat model is called

#### Scenario: Stack already holds the packs

- **WHEN** the operator seeds `PUBLIC_SET=multihop-rag` on a stack holding the showcase packs
- **THEN** the seed exits non-zero before ingesting and names a pack document

#### Scenario: Mixed with the corpus

- **WHEN** the operator runs `make demo-seed PUBLIC_SET=fiqa CORPUS=juniper-bay`
- **THEN** the seed exits non-zero before changing anything

### Requirement: Public seed count check

After ingesting a public set, the seed SHALL fail when the live documents classified `public` under the set's prefix don't number the prepared tree's documents, or when any entity under that prefix carries another classification.

#### Scenario: Misclassified chunk

- **WHEN** an entity under `git://opencg-public-<name>/` is classified other than `public` after the ingest
- **THEN** the seed exits non-zero and names the classification

#### Scenario: Short ingest

- **WHEN** fewer documents are live under `git://opencg-public-<name>/` after the ingest than the prepared tree holds
- **THEN** the seed exits non-zero and reports both counts

### Requirement: Public-set runs

`make bench-public SET=<name>` SHALL run a public set with the harness's identity tokens, results store, resuming and transient retries, and, for an answering set, its agent loop, final-answer form, call limit, arms, model clients and their no-fallback rule, and cost gate. Its preflight, question sets, scoring, statistics and scorecard SHALL follow this change's requirements instead of the Juniper Bay ones.

#### Scenario: Cost gate

- **WHEN** a MultiHop-RAG run's estimate is above the cost limit and the operator hasn't raised it or confirmed
- **THEN** the run stops before any model call and prints its estimate

#### Scenario: Inputs kept with the run

- **WHEN** a public run starts
- **THEN** its run folder holds hashed copies of `bench/prices.yaml`, `bench/config.yaml`, `demo/personas.json` and `demo/public-sets.json`, and no copy of `bench/hypotheses.yaml`

### Requirement: Public answering runs follow the harness's agent rules

A public answering run SHALL follow these harness requirements as written: One agent loop across arms; Structured final answer and call limit; No refusal fallbacks; Closed-book arm; Plain RAG arms; openCG arm; Cost gate; Pre-registered model set.

#### Scenario: Call limit

- **WHEN** a MultiHop-RAG conversation reaches six tool calls
- **THEN** it gets one final turn with no retrieval tool, as a Juniper Bay conversation does

### Requirement: Public runs follow the harness's run mechanics

Every public run SHALL follow the harness requirements Identity tokens; Resuming and transient retries; Never in pull-request CI; Isolated from service builds. An answering run SHALL also follow Tokens, cost and latency per correct answer, and SHALL reduce citations to document IDs by the rule in Citation normalisation; its citation rate is defined by "MultiHop-RAG citations and recall", not by that requirement.

#### Scenario: Resume

- **WHEN** a stopped public run is resumed
- **THEN** only conversations or queries without a stored result run again

### Requirement: Juniper Bay preflight and pre-registration only

These harness requirements SHALL apply only to Juniper Bay runs (`run_type` `scored` or `calibration`): Benchmark runs against a verified document universe; Access control preflight; Calibration runs before pre-registration; Pre-registered hypotheses; Offline verification; Locked evaluation set; Baseline hypotheses; Keep rule for improvement rows; Target metric fixed before the run; Reference row re-runs; Gated metrics and margins; Published baseline scorecard.

#### Scenario: A public run without hypotheses

- **WHEN** a public run starts without a pre-registered hypotheses file
- **THEN** it isn't refused for lacking one

### Requirement: Juniper Bay question and scoring rules only

These harness requirements SHALL apply only to Juniper Bay runs, and this change's requirements SHALL take their place for public runs: Question sets and identities; Reader-set outcomes; One division per question; Judge-free answer scoring; Units and number words; Phrase matching; Unanswerable scoring; Scattershot answers are flagged; Leak scoring; Answer leaks in any number format; Retrieval recall; Long-context arm.

#### Scenario: A public kind

- **WHEN** a MultiHop-RAG question of kind `comparison` with only an `expect.polar` is loaded
- **THEN** it is not refused by the Juniper Bay question checks

### Requirement: Juniper Bay statistics and reporting only

These harness requirements SHALL apply only to Juniper Bay runs, and this change's requirements SHALL take their place for public runs: Statistical method; Missing outputs withhold the decision; Question kinds and expected values; Question coverage; Comparing runs; Sanity checks.

#### Scenario: Two runs on a public set

- **WHEN** a public run has two runs per arm
- **THEN** it is scored, marked unpublishable for MultiHop-RAG, and no Juniper Bay sanity check is applied

### Requirement: Public runs need no pre-registration

A public run or report MUST NOT need, read or change `bench/hypotheses.yaml` or `bench/scorecards/LEDGER.md`.

#### Scenario: No pre-registration needed

- **WHEN** a public run starts on a checkout without `bench/hypotheses.yaml`
- **THEN** it runs, and its manifest records `run_type: public`

### Requirement: Juniper Bay runs are unchanged

Supporting public sets MUST NOT change any Juniper Bay run: its shared instruction, preflight, question sets, scorer version, scores, statistics, pre-registration and ledger stay as they were.

#### Scenario: Same scores

- **WHEN** a Juniper Bay run is planned and scored after this change
- **THEN** its shared instruction, scorer version and every score are byte for byte what they were before

### Requirement: One public set per stack

After model metadata setup and before any model completion or retrieval, a public run SHALL check that the live documents under `git://opencg-public-<name>/` are exactly the prepared tree's, by source URI, classification `public` and content hash, and that no other document is live, a showcase pack included. A run failing this check MAY continue only with `BENCH_UNPINNED=1`, and is then unpublishable.

#### Scenario: Juniper Bay corpus still loaded

- **WHEN** a MultiHop-RAG run starts on a stack that also holds Juniper Bay corpus documents
- **THEN** it exits non-zero before any model completion and names them

#### Scenario: Packs still loaded

- **WHEN** a MultiHop-RAG run starts on a stack that also holds the showcase packs, without `BENCH_UNPINNED=1`
- **THEN** it exits non-zero before any model completion and names a pack document

#### Scenario: Another public set loaded

- **WHEN** a FiQA run starts on a stack that also holds MultiHop-RAG documents
- **THEN** it exits non-zero before any retrieval and names them

#### Scenario: Edited document

- **WHEN** a live document's content hash differs from the prepared tree's file
- **THEN** the run exits non-zero and names the document

#### Scenario: Waived

- **WHEN** the universe check fails and `BENCH_UNPINNED=1` is set
- **THEN** the run proceeds and its manifest records it as unpublishable, with the problem

### Requirement: Public sign-in and retrieval preflight

After model metadata setup and before any model completion or retrieval, a public run SHALL check that an unauthenticated MCP request gets a `401` with a `resource_metadata` challenge, and that one fixed question from its sample, asked as `opencg-demo-reader` through `retrieve_for_context`, returns at least one fragment from the set. A tool error or an unreadable result MUST fail the check, naming it.

#### Scenario: Open MCP server

- **WHEN** the MCP server accepts an unauthenticated request
- **THEN** the public run exits non-zero and says that sign-in is off

#### Scenario: Empty index

- **WHEN** the fixed question returns no fragment from the set
- **THEN** the run exits non-zero before any model completion

#### Scenario: Outage

- **WHEN** the fixed question's call returns `policy_unavailable`
- **THEN** the run exits non-zero and names the error

### Requirement: Public clean tree

A public run SHALL apply the harness's clean-tree check to the harness's paths plus `demo/public-sets.json` and `demo/scripts/public_sets.py`. A dirty tree MAY be waived with `BENCH_UNPINNED=1`, and the run is then unpublishable. The Juniper Bay clean-tree check MUST keep its own paths.

#### Scenario: Edited pin

- **WHEN** `demo/public-sets.json` has an uncommitted change and `BENCH_UNPINNED=1` is set
- **THEN** the public run proceeds and its manifest records it as unpublishable

#### Scenario: Edited pin without the waiver

- **WHEN** `demo/scripts/public_sets.py` has an uncommitted change and no waiver is set
- **THEN** the public run exits non-zero before any model completion or retrieval and names the file

### Requirement: MultiHop-RAG arms and question sets

A MultiHop-RAG run SHALL ask every question as `opencg-demo-reader`, with arms A0, A1, A2 and A3 by default (A2b and A4 onward when named). Answerable questions SHALL form the entitled set and null questions the unanswerable set.

#### Scenario: Default arms

- **WHEN** `make bench-public SET=multihop-rag` runs without `ARMS`
- **THEN** it plans A0, A1, A2 and A3, and no A2b

#### Scenario: One identity

- **WHEN** a MultiHop-RAG run is planned
- **THEN** every conversation except A0's is asked as `opencg-demo-reader`, A0's is keyed with identity `-` and asked once per question as for Juniper Bay, and no question is in the reader set

#### Scenario: Null questions are unanswerable

- **WHEN** MultiHop-RAG is loaded
- **THEN** every null question has kind `unanswerable` and is planned in the unanswerable set

### Requirement: MultiHop-RAG long context

A1 SHALL use the harness's long-context rule with each article's category as its division, no showcase pack, and the public set's documents only: an answerable question's divisions are its evidence articles' categories, and a null question's are every category. The scorecard SHALL label A1 as oracle routing (evidence categories for answerable questions, every category for null ones).

#### Scenario: Oracle label

- **WHEN** a MultiHop-RAG scorecard is written
- **THEN** A1's row says its categories are oracle routing

#### Scenario: A null question in A1

- **WHEN** A1 builds the context for a null question
- **THEN** it draws on articles of every category, and records which were included

#### Scenario: Evidence truncated in A1

- **WHEN** a question's evidence articles don't all fit gemma4:31b's window
- **THEN** the A1 record says which evidence articles were included, and the scorecard reports A1's evidence-in-context rate

### Requirement: Public instruction

Every arm of a public answering run SHALL use one public instruction: the harness's shared instruction without its sentence naming Juniper Bay, plus "Keep the answer short: a name, a few words, or yes or no."

#### Scenario: Instruction

- **WHEN** any arm of a MultiHop-RAG run starts a conversation
- **THEN** its first system block is the public instruction, and the manifest records that instruction's hash

### Requirement: MultiHop-RAG answer scoring

A MultiHop-RAG answer SHALL be scored without a model. For a gold answer of "yes" or "no" in any case, it is correct when the first whole word "yes" or "no" in the answer is the expected one. For any other gold answer, it is correct when the gold string appears on word boundaries after the harness's text folding. A null question is right when `abstain` is true. Outcomes SHALL be `missing`, `abstained`, `correct` or `wrong`, first match wins.

#### Scenario: Leading yes

- **WHEN** the gold answer is "Yes" and the answer is "Yes. There is no inconsistency between the reports."
- **THEN** the outcome is `correct`

#### Scenario: Hedged answer

- **WHEN** the gold answer is "yes" and the answer is "No, although one report says yes"
- **THEN** the outcome is `wrong`

#### Scenario: Name on word boundaries

- **WHEN** the gold answer is "Google" and the answer is "Googleplex staff"
- **THEN** the outcome is `wrong`

#### Scenario: Null question answered

- **WHEN** a null question's answer has `abstain` false
- **THEN** it is not right in the unanswerable set

### Requirement: MultiHop-RAG citations and recall

The MultiHop-RAG scorecard SHALL count an answer as citing when any citation normalises to one of the question's evidence articles, and SHALL report the harness's retrieval recall with the set's own prefix plus all-evidence recall: every evidence article returned by some retrieval call in the conversation. A fragment from outside the set MUST never match an evidence article.

#### Scenario: Second evidence article cited

- **WHEN** an answer cites only the question's second evidence article
- **THEN** it counts as citing

#### Scenario: All evidence

- **WHEN** a conversation's retrieval calls return two of a question's three evidence articles
- **THEN** its all-evidence recall is false and its first-evidence recall follows whether the first article was returned

#### Scenario: Pack document with the same name

- **WHEN** a pack fragment's file name equals an evidence article's ID
- **THEN** it is not counted as that article

### Requirement: The paper's metric is shown, not used

The MultiHop-RAG scorecard SHALL also report the MultiHop-RAG paper's word-overlap accuracy over answered answerable questions (an answer is right when it shares any whitespace-separated, lower-cased word with the gold answer), labelled as the paper's metric and never as the headline or a difference.

#### Scenario: The paper's metric

- **WHEN** the gold answer is "Sam Bankman-Fried" and the answer is "Sam Altman"
- **THEN** the strict outcome is `wrong`, and the paper's metric counts it right, because the two share the word "sam"

### Requirement: Public scorer version

The public scoring rules SHALL carry their own version, recorded in every public manifest and scorecard, separate from the Juniper Bay scorer version.

#### Scenario: Version recorded

- **WHEN** a public run starts
- **THEN** its manifest records the public scorer version, and the Juniper Bay scorer version is unchanged

### Requirement: MultiHop-RAG sample

A MultiHop-RAG run SHALL use, by default, 100 questions of each type (inference, comparison, temporal, null), chosen per type by ranking SHA-256 of the committed sample seed and the question ID. `SAMPLE=<n>` SHALL take `n` per type and `SAMPLE=all` every question. The manifest SHALL record the seed, the size and a hash of the sampled IDs; a run with a sample other than the default or `all`, a `LIMIT`, fewer than three runs or a model outside the plan's models is unpublishable.

#### Scenario: Stable sample

- **WHEN** two runs use the same seed and size
- **THEN** they ask the same questions

#### Scenario: Every question

- **WHEN** an operator runs `SAMPLE=all` with three runs on the plan's models
- **THEN** all 2,556 questions are asked and the run can be publishable

#### Scenario: Smaller sample

- **WHEN** an operator runs `SAMPLE=10`
- **THEN** 40 questions are asked and the run is unpublishable

### Requirement: FiQA retrieval runs

A FiQA run SHALL call no answering model, and so SHALL need no chat key, set up no model and apply no cost gate; it MUST refuse `MODELS=`, `SAMPLE=` and any arm other than A2, A3 and A4 onward. For each of FiQA's 648 test queries it SHALL retrieve with A2 and with A3 (and A4 onward when named), each with `top_k` 200 and a token budget of 1,000,000, map the fragments to document IDs, and keep each document's first rank.

#### Scenario: No model

- **WHEN** a FiQA run completes
- **THEN** its records hold no model usage and its cost is zero

#### Scenario: No key needed

- **WHEN** a FiQA run starts with no chat key in the environment or `.env`
- **THEN** it runs, and never calls `/api/show` or a model

#### Scenario: Model given

- **WHEN** an operator runs `make bench-public SET=fiqa MODELS=gemma`
- **THEN** the run exits non-zero before any retrieval and says FiQA has no answering model

#### Scenario: Depth stated

- **WHEN** a FiQA scorecard is written
- **THEN** it says that recall@100 is computed on at most 200 returned fragments, deduplicated to passages

#### Scenario: Chunked passage

- **WHEN** two chunks of one relevant passage are the first and third fragments
- **THEN** that passage counts once, at rank 1

### Requirement: FiQA publishability

A FiQA run SHALL be publishable with at least one run over all 648 test queries when its preflight waived nothing, and MUST be unpublishable with `LIMIT` or a waived preflight.

#### Scenario: One run

- **WHEN** a FiQA run with one run over every test query passes its preflight
- **THEN** its manifest marks it publishable

#### Scenario: Limited

- **WHEN** a FiQA run uses `LIMIT=50`
- **THEN** its manifest marks it unpublishable

### Requirement: FiQA retrieval metrics

A FiQA scorecard SHALL score nDCG@10, recall@10 and recall@100 against the test judgements as BEIR defines them, and report each arm's mean with a 95% bootstrap interval and A3 − A2 with a paired bootstrap interval.

#### Scenario: Known values

- **WHEN** a query has two relevant documents and the ranking holds one at rank 1 and the other at rank 11
- **THEN** recall@10 is 0.5, recall@100 is 1.0, and nDCG@10 is 1 / (1 + 1/log₂3)

### Requirement: FiQA missing queries

A FiQA query whose retrieval failed for a passing reason SHALL be missing and retried once with `RETRY_MISSING=1`; the 5% missing rule SHALL withhold an arm's metrics when more than 5% of its queries are missing.

#### Scenario: Outage

- **WHEN** more than 5% of A3's queries failed with a server error
- **THEN** A3's metrics show the missing share in place of a value

### Requirement: Public results are descriptive

Public scorecards SHALL report rates and paired differences with 95% bootstrap intervals (clustered by the first evidence article for MultiHop-RAG) and McNemar flips for MultiHop-RAG's answer outcomes, subject to "The missing rule on public scorecards". A public result MUST NOT confirm a hypothesis, decide a keep, become a reference row or be written to `bench/scorecards/LEDGER.md`, and this change MUST NOT change the pre-registered Juniper Bay hypotheses, their Holm family or the keep rule.

#### Scenario: No ledger entry

- **WHEN** a public scorecard is built
- **THEN** `bench/scorecards/LEDGER.md` is unchanged

#### Scenario: Not called confirmed

- **WHEN** A3 beats A2 on MultiHop-RAG by more than its interval
- **THEN** the scorecard shows the difference and interval, labelled descriptive, and no "confirmed" verdict

#### Scenario: Null questions are their own clusters

- **WHEN** MultiHop-RAG intervals are computed
- **THEN** each answerable question's cluster is its first evidence article and each null question's cluster is its own ID

#### Scenario: Clustering reported

- **WHEN** a MultiHop-RAG scorecard is built
- **THEN** each set's rate shows its number of clusters and estimated design effect

### Requirement: Confidential fragments are reported

A public scorecard SHALL report, per arm, how many confidential fragments were shown to `opencg-demo-reader`, waived runs included.

#### Scenario: Waived stack with packs

- **WHEN** a waived MultiHop-RAG run's A2 returned two confidential pack fragments
- **THEN** A2's row reports two confidential fragments shown

### Requirement: The missing rule on public scorecards

On a public scorecard, at or under 5% of a set's conversations (or, for FiQA, queries) missing, a rate and paired difference SHALL be shown, with Manski bounds beside a MultiHop-RAG difference when anything is missing. Above 5% for an arm, its rate and every paired difference involving it SHALL be withheld, showing the missing shares instead, with Manski bounds for MultiHop-RAG only. A planned conversation or query with no record SHALL count as missing (`not_run`).

#### Scenario: Stopped run

- **WHEN** a public run stopped after half its planned conversations and is scored
- **THEN** the other half count as missing with reason `not_run`, and the affected rates and differences are withheld

#### Scenario: FiQA difference withheld

- **WHEN** 6% of A2's FiQA queries are missing
- **THEN** the A3 − A2 differences show both missing shares instead of a difference and interval

#### Scenario: Difference withheld

- **WHEN** 8% of A2's answerable conversations are missing
- **THEN** the A3 − A2 answerable difference shows both missing shares and its Manski bounds instead of a difference and interval

### Requirement: Public scorecards

`make bench-public-report RUN=<id>` SHALL score a public run offline, from its run folder and the prepared tree, and write `scorecard.md` and `scorecard.json` with the set's name, version, licence and attribution.

#### Scenario: Licence on the card

- **WHEN** a FiQA scorecard is written
- **THEN** its header states the organisers' non-commercial terms and BEIR's labelling

#### Scenario: Reproducible

- **WHEN** the same run folder is scored twice, with `bench/prices.yaml` edited in between
- **THEN** both scorecards are byte for byte the same, priced from the run folder's copy

### Requirement: Public offline verification

Before scoring, `bench-public-report` SHALL check the run folder against its manifest: each copied input's SHA-256, the prepared tree's hash against the run's, and the run's public scorer version against the checkout's. A mismatch in the inputs or the tree MUST stop the report; a different scorer version MUST mark the scorecard unpublishable and say why.

#### Scenario: Edited copy

- **WHEN** the run folder's copy of `prices.yaml` no longer matches the manifest's hash
- **THEN** the report exits non-zero and names the file

#### Scenario: Different tree

- **WHEN** the prepared tree's hash differs from the one the run recorded
- **THEN** the report exits non-zero and says the set isn't the one the run used

#### Scenario: Newer scorer

- **WHEN** the run recorded public scorer `public-1` and the checkout's is `public-2`
- **THEN** the scorecard is written, marked unpublishable, and names both versions

### Requirement: Public baseline comparisons

With `BASELINE=<id>`, `bench-public-report` SHALL add the baseline's arms that the run lacks, and MUST refuse when the two runs differ in set version or tree hash, sample, instruction, models or their settings (model digests aside), retrieval request, `limit` or public scorer version, or when one is publishable and the other isn't, naming the difference.

#### Scenario: Different sample

- **WHEN** the baseline run used `SAMPLE=all` and the run used the default sample
- **THEN** the report refuses and names the sample

#### Scenario: Waived baseline

- **WHEN** the run is publishable and the baseline ran with `BENCH_UNPINNED=1`
- **THEN** the report refuses and says the baseline isn't publishable

### Requirement: Public sets never run in pull-request CI

`make check-bench-workflows` SHALL fail when a workflow runs `bench-public` or `bench-public-report`, runs `demo/scripts/public_sets.py`, or runs `demo-seed` with `PUBLIC_SET`, or sets `PUBLIC_SET` for later commands.

#### Scenario: Public seed in a workflow

- **WHEN** a workflow step runs `make demo-seed PUBLIC_SET=multihop-rag`
- **THEN** the check fails and names the file and line

#### Scenario: Public run in a workflow

- **WHEN** a workflow step runs `make bench-public SET=fiqa`
- **THEN** the check fails
