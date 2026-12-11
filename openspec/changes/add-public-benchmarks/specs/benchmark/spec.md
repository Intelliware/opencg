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

`prepare` SHALL convert a verified download into one Markdown file per document and one question file, deterministically, and record the tree's hash. A MultiHop-RAG document MUST start with its title as a heading followed by its source, author, published date, category and URL, then its body. A FiQA document MUST hold the passage text and be named by its BEIR document ID. A prepared tree whose files changed since it was recorded MUST be rebuilt from the verified download.

#### Scenario: Same download, same tree

- **WHEN** the same pinned files are converted twice
- **THEN** both trees have the same tree hash

#### Scenario: Metadata in the text

- **WHEN** a MultiHop-RAG article is converted
- **THEN** its Markdown file states its source and published date before the body, so retrieval and the model can see them

#### Scenario: Edited prepared file

- **WHEN** a file under a prepared tree is edited and `prepare` runs again
- **THEN** the tree is rebuilt, and its tree hash is the original one

### Requirement: Seeding a public set

`make demo-seed PUBLIC_SET=<name>[@<version>]` SHALL prepare the set, set up the demo personas and service accounts, and ingest the set's documents in one run with classification `public` and knowledge-graph text extraction off, without ingesting any showcase pack. It MUST refuse `PUBLIC_SET` combined with `CORPUS`, `CORPUS_DIR` or an explicit `PACK`, and MUST fail when the live document count under the set's prefix differs from the prepared tree's.

#### Scenario: Extraction is off

- **WHEN** a public set is seeded on a stack whose chat key is set
- **THEN** ingestion runs with text extraction disabled, so no chat model is called

#### Scenario: Mixed with the corpus

- **WHEN** the operator runs `make demo-seed PUBLIC_SET=fiqa CORPUS=juniper-bay`
- **THEN** the seed exits non-zero before changing anything

#### Scenario: Short ingest

- **WHEN** fewer documents are live under `git://opencg-public-<name>/` after the ingest than the prepared tree holds
- **THEN** the seed exits non-zero and reports both counts

### Requirement: Public-set runs

`make bench-public SET=<name>` SHALL run a public set with the harness's agent loop, final-answer form, call limit, arms, model clients and their no-fallback rule, identity tokens, cost gate, results store, resuming and transient retries. Its preflight, question sets, scoring, statistics and scorecard SHALL follow this change's requirements instead of the Juniper Bay ones, and it MUST NOT need, read or change `bench/hypotheses.yaml` or `bench/scorecards/LEDGER.md`.

#### Scenario: No pre-registration needed

- **WHEN** a public run starts on a checkout without `bench/hypotheses.yaml`
- **THEN** it runs, and its manifest records `run_type: public`

#### Scenario: Cost gate

- **WHEN** a MultiHop-RAG run's estimate is above the cost limit and the operator hasn't raised it or confirmed
- **THEN** the run stops before any model call and prints its estimate

### Requirement: Juniper Bay runs are unchanged

Supporting public sets MUST NOT change any Juniper Bay run: its shared instruction, preflight, question sets, scorer version, scores, statistics, pre-registration and ledger stay as they were.

#### Scenario: Same scores

- **WHEN** a Juniper Bay run is planned and scored after this change
- **THEN** its shared instruction, scorer version and every score are byte for byte what they were before

### Requirement: One public set per stack

Before any model call or retrieval, a public run SHALL check that the live documents under `git://opencg-public-<name>/` are exactly the prepared tree's, by source URI, classification `public` and content hash; that the showcase packs are all present or all absent; and that no other document is live. A run failing this check MAY continue only with `BENCH_UNPINNED=1`, and is then unpublishable.

#### Scenario: Juniper Bay corpus still loaded

- **WHEN** a MultiHop-RAG run starts on a stack that also holds Juniper Bay corpus documents
- **THEN** it exits non-zero before any model call and names them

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

Before any model call or retrieval, a public run SHALL check that an unauthenticated MCP request gets a `401` with a `resource_metadata` challenge, and that one fixed question from its sample, asked as `opencg-demo-reader` through `retrieve_for_context`, returns at least one fragment from the set. A tool error or an unreadable result MUST fail the check, naming it.

#### Scenario: Open MCP server

- **WHEN** the MCP server accepts an unauthenticated request
- **THEN** the public run exits non-zero and says that sign-in is off

#### Scenario: Empty index

- **WHEN** the fixed question returns no fragment from the set
- **THEN** the run exits non-zero before any model call

#### Scenario: Outage

- **WHEN** the fixed question's call returns `policy_unavailable`
- **THEN** the run exits non-zero and names the error

### Requirement: MultiHop-RAG arms and question sets

A MultiHop-RAG run SHALL ask every question as `opencg-demo-reader`, with arms A0, A1, A2 and A3 by default (A2b and A4 onward when named). Answerable questions SHALL form the entitled set and null questions the unanswerable set.

#### Scenario: Default arms

- **WHEN** `make bench-public SET=multihop-rag` runs without `ARMS`
- **THEN** it plans A0, A1, A2 and A3, and no A2b

#### Scenario: One identity

- **WHEN** a MultiHop-RAG run is planned
- **THEN** every conversation is asked as `opencg-demo-reader`, and no question is in the reader set

### Requirement: MultiHop-RAG long context

A1 SHALL use the harness's long-context rule with each article's category as its division: an answerable question's divisions are its evidence articles' categories, and a null question's are every category.

#### Scenario: A null question in A1

- **WHEN** A1 builds the context for a null question
- **THEN** it draws on articles of every category, and records which were included

#### Scenario: Evidence truncated in A1

- **WHEN** a question's evidence articles don't all fit gemma4:31b's window
- **THEN** the A1 record says which evidence articles were included, and the scorecard reports A1's evidence-in-context rate

### Requirement: Public instruction

Every arm of a public run SHALL use one public instruction: the harness's shared instruction without its sentence naming Juniper Bay, plus "Keep the answer short: a name, a few words, or yes or no."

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

### Requirement: The paper's metric is shown, not used

The MultiHop-RAG scorecard SHALL also report the MultiHop-RAG paper's word-overlap accuracy (an answer is right when it shares any whitespace-separated, lower-cased word with the gold answer), labelled as the paper's metric and never as the headline or a difference.

#### Scenario: The paper's metric

- **WHEN** the gold answer is "Sam Bankman-Fried" and the answer is "Sam Altman"
- **THEN** the strict outcome is `wrong`, and the paper's metric counts it right, because the two share the word "sam"

### Requirement: Public scorer version

The public scoring rules SHALL carry their own version, recorded in every public manifest and scorecard, separate from the Juniper Bay scorer version.

#### Scenario: Version recorded

- **WHEN** a public run starts
- **THEN** its manifest records the public scorer version, and the Juniper Bay scorer version is unchanged

### Requirement: MultiHop-RAG sample

A MultiHop-RAG run SHALL use, by default, 100 questions of each type (inference, comparison, temporal, null), chosen per type by ranking SHA-256 of the committed sample seed and the question ID. `SAMPLE=<n>` SHALL take `n` per type and `SAMPLE=all` every question. The manifest SHALL record the seed, the size and a hash of the sampled IDs; a run with a non-default sample, a `LIMIT`, fewer than three runs or a model outside the plan's models is unpublishable.

#### Scenario: Stable sample

- **WHEN** two runs use the same seed and size
- **THEN** they ask the same questions

#### Scenario: Smaller sample

- **WHEN** an operator runs `SAMPLE=10`
- **THEN** 40 questions are asked and the run is unpublishable

### Requirement: FiQA retrieval runs

A FiQA run SHALL call no answering model. For each of FiQA's 648 test queries it SHALL retrieve with A2 and with A3 (and A4 onward when named), each with `top_k` 200 and a token budget of 1,000,000, map the fragments to document IDs, and keep each document's first rank.

#### Scenario: No model

- **WHEN** a FiQA run completes
- **THEN** its records hold no model usage and its cost is zero

#### Scenario: Chunked passage

- **WHEN** two chunks of one relevant passage are the first and third fragments
- **THEN** that passage counts once, at rank 1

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

Public scorecards SHALL report rates and paired differences with 95% bootstrap intervals (clustered by the first evidence article for MultiHop-RAG), McNemar flips and, when anything is missing, Manski bounds, under the harness's 5% missing rule. A public result MUST NOT confirm a hypothesis, decide a keep, become a reference row or be written to `bench/scorecards/LEDGER.md`, and this change MUST NOT change the pre-registered Juniper Bay hypotheses, their Holm family or the keep rule.

#### Scenario: No ledger entry

- **WHEN** a public scorecard is built
- **THEN** `bench/scorecards/LEDGER.md` is unchanged

#### Scenario: Not called confirmed

- **WHEN** A3 beats A2 on MultiHop-RAG by more than its interval
- **THEN** the scorecard shows the difference and interval, labelled descriptive, and no "confirmed" verdict

#### Scenario: Clustering reported

- **WHEN** a MultiHop-RAG scorecard is built
- **THEN** each set's rate shows its number of clusters and estimated design effect

### Requirement: Public scorecards and comparisons

`make bench-public-report RUN=<id>` SHALL score a public run offline, from its run folder and the prepared tree, and write `scorecard.md` and `scorecard.json` with the set's name, version, licence and attribution. With `BASELINE=<id>`, it SHALL add the baseline's arms that the run lacks, and MUST refuse when the two runs differ in set version or tree hash, sample, instruction, models or their settings, public scorer version or pack state, naming the difference.

#### Scenario: Licence on the card

- **WHEN** a FiQA scorecard is written
- **THEN** its header states the organisers' non-commercial terms and BEIR's labelling

#### Scenario: Different sample

- **WHEN** the baseline run used `SAMPLE=all` and the run used the default sample
- **THEN** the report refuses and names the sample

#### Scenario: Reproducible

- **WHEN** the same run folder is scored twice
- **THEN** both scorecards are byte for byte the same

### Requirement: Public sets never run in pull-request CI

`make check-bench-workflows` SHALL fail when a workflow runs `bench-public` or `bench-public-report`, runs `demo/scripts/public_sets.py`, or runs `demo-seed` with `PUBLIC_SET`, or sets `PUBLIC_SET` for later commands.

#### Scenario: Public seed in a workflow

- **WHEN** a workflow step runs `make demo-seed PUBLIC_SET=multihop-rag`
- **THEN** the check fails and names the file and line

#### Scenario: Public run in a workflow

- **WHEN** a workflow step runs `make bench-public SET=fiqa`
- **THEN** the check fails
