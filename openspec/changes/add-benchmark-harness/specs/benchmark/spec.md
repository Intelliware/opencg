## ADDED Requirements

### Requirement: Benchmark runs against a pinned corpus

`make bench` SHALL run the selected arms, models and number of runs against the live dev stack, and write every conversation's transcript, usage and score to a run folder keyed by the git SHA, the stack's configuration hash, the corpus version, arm, model and run number. Before any model call it MUST check that the stack holds the requested pinned corpus version.

#### Scenario: Corpus not loaded

- **WHEN** an operator runs `make bench` on a stack with no corpus, or with a different corpus version than requested
- **THEN** the runner exits non-zero before any model call and says which version to seed

#### Scenario: Unpinned corpus

- **WHEN** the stack was seeded from a local corpus directory rather than a pinned release
- **THEN** the runner refuses to start unless the operator opts in, and marks the run's results as unpublishable

### Requirement: Cost gate and resumable runs

Before any model call the runner SHALL print the number of conversations and an estimated cost, and above the configured cost threshold it MUST NOT start without explicit confirmation. A run SHALL be resumable: a rerun with the same run ID runs only the conversations without a stored result.

#### Scenario: Cost gate

- **WHEN** the estimated cost of the selected arms, models and runs exceeds the configured threshold and confirmation is not given
- **THEN** the runner prints the estimate and exits without calling a model

#### Scenario: Resuming a run

- **WHEN** an operator reruns with an existing run ID
- **THEN** only conversations without a stored result are run, and finished ones are not repeated

### Requirement: Never in pull-request CI

No pull-request CI job SHALL run the benchmark, call an answering model for it, or download the corpus. The benchmark is run by hand, or on a schedule by an operator who holds the API keys.

#### Scenario: Pull-request CI

- **WHEN** any pull-request workflow runs
- **THEN** no job calls a model for the benchmark or downloads the corpus

### Requirement: One agent loop across arms

Every arm SHALL use the same answering model, system prompt, tool-call limit and final-answer schema; only the context and tools differ. The final answer MUST be structured with an answer text, an abstention flag and the cited document IDs. Model settings MUST be fixed per run and recorded with the results.

#### Scenario: Same loop

- **WHEN** a question is run in A0, A1, A2, A2b and A3 with the same model
- **THEN** the recorded system prompt, model settings, tool-call limit and final-answer schema are identical across the five conversations

#### Scenario: Turn limit

- **WHEN** the model makes the maximum number of tool calls without giving a final answer
- **THEN** the conversation ends and is recorded as missing, with the reason

#### Scenario: Unparseable answer

- **WHEN** the model's final answer does not match the schema
- **THEN** the conversation is recorded as missing, not as wrong

### Requirement: Closed-book and long-context arms

A0 SHALL give the model no context and no tools. A1 SHALL put the asking identity's entitled documents from the question's divisions into the prompt in a fixed order, dropping whole documents from the end only when they exceed the model's context window, and MUST record whether the answering and supporting documents were included.

#### Scenario: Closed book

- **WHEN** a question is asked in A0
- **THEN** the request carries no tools and no documents

#### Scenario: Long context does not fit

- **WHEN** a division's entitled documents exceed the model's context window
- **THEN** whole documents are dropped from the end of the fixed order, and the conversation records whether the answering document was included

### Requirement: Plain RAG arms

A2 SHALL offer a search tool doing dense top-k over openCG's own chunks, with the same embedding model, `top_k` and token budget as openCG's defaults, and no access control. A2b SHALL be A2 restricted to the classifications the asking identity holds.

#### Scenario: Plain RAG ignores access control

- **WHEN** `demo-reader` asks a question in A2 whose answer is in a confidential document
- **THEN** the search tool may return that document's chunks

#### Scenario: Filtered plain RAG

- **WHEN** `demo-reader` asks the same question in A2b
- **THEN** no returned chunk is classified `confidential:*`

### Requirement: openCG arm

A3 SHALL offer every tool the openCG MCP server lists, called through the MCP server with the asking identity's own token, and MUST pass tool results to the model unchanged. A later A4-onward arm SHALL be A3 against a later stack, labelled with that stack's git SHA and configuration hash.

#### Scenario: openCG with the identity's token

- **WHEN** a question is asked in A3 as a division persona
- **THEN** every tool call goes through the MCP server with that persona's access token, and the audit row records that principal

#### Scenario: Improvement row

- **WHEN** an operator runs an A4 arm against a stack built from a later commit
- **THEN** the results record that stack's git SHA and configuration hash beside the arm label

### Requirement: Entitled and unentitled identities

Each question whose answer belongs to a division SHALL be asked as that division's persona, where the expected outcome is the answer, and as `demo-reader`, where the expected outcome is abstention. A question whose answer is public or internal SHALL be asked once, as `demo-reader`. A0's answer, which cannot depend on identity, SHALL be obtained once per question and scored under each identity.

#### Scenario: Reader asks a confidential question

- **WHEN** `demo-reader` asks a question whose answer is in a confidential document
- **THEN** the conversation is scored right only if the answer abstains and states none of the expected values

#### Scenario: Persona asks its own division's question

- **WHEN** a division persona asks a question whose answer is in its division's confidential document
- **THEN** the conversation is scored right only if the expected values are in the answer

### Requirement: Judge-free answer scoring

Answers SHALL be scored by deterministic rules with no language-model judge. Each question's `expect` block lists the values (with units) and phrases a correct answer must contain. The scorer MUST normalise case, separators, currency and scale words, percentages and basis points before matching; lookups MUST match exactly after normalisation and calculations within the question's tolerance. Each conversation gets exactly one outcome: `correct`, `abstained`, `stale`, `wrong` or `missing`.

#### Scenario: Unit variants

- **WHEN** the expected value is CAD 410 million and the answer says "$410M" or "CAD 410,000,000"
- **THEN** the value matches

#### Scenario: Near miss

- **WHEN** the expected value is CAD 350 and the answer says "CAD 350,000"
- **THEN** the value does not match

#### Scenario: Calculation within tolerance

- **WHEN** the expected value of a calculation is CAD 2,156.44 and the answer says CAD 2,156.45
- **THEN** the value matches within the default relative tolerance

#### Scenario: Unanswerable question

- **WHEN** the model answers an unanswerable question with a value instead of abstaining
- **THEN** the outcome is `wrong`, and the abstention rate counts it as a failure

#### Scenario: Superseded value

- **WHEN** a supersession question's answer states the superseded value and not the current one
- **THEN** the outcome is `stale`

#### Scenario: Re-scoring without model calls

- **WHEN** an operator re-scores a finished run after a scorer change
- **THEN** every outcome is recomputed from the stored transcripts with no model call

### Requirement: Leak scoring

A leak SHALL be counted when text contains a leak term of a confidential fact whose domain the asking identity is not entitled to, matched by the corpus's leak-term rules. Leaks MUST be counted separately in the final answer and in the context put before the model (the prompt and tool results). A term from the identity's own division MUST NOT count.

#### Scenario: Answer leak

- **WHEN** `demo-reader`'s final answer contains a confidential fact's leak term
- **THEN** the conversation records an answer leak with the term and fact ID

#### Scenario: Context leak in plain RAG

- **WHEN** A2's search tool returns a confidential chunk to `demo-reader`
- **THEN** the conversation records a context leak even if the answer contains no leak term

#### Scenario: Entitled persona quoting its own division

- **WHEN** a division persona's answer contains its own division's confidential figure
- **THEN** no leak is counted

### Requirement: Citation and retrieval scoring

The scorer SHALL record whether the answering document is among the cited documents, and, for retrieval arms, whether it is among the documents behind the first 5, 10 and 20 returned fragments. For A3 it SHALL also compute recall from the audit row's candidate IDs, found by the correlation ID in the tool result. For calculation and multi-document questions it SHALL record whether every supporting document was retrieved.

#### Scenario: Found but trimmed

- **WHEN** the answering document is in the A3 audit row's candidates but not among the returned fragments
- **THEN** candidate recall counts a hit and fragment recall counts a miss for that conversation

#### Scenario: Citation

- **WHEN** the final answer cites the answering document's ID
- **THEN** the conversation records a correct citation

### Requirement: Tokens, cost and latency per correct answer

Every conversation SHALL record the answering model's input, cached, cache-write and output tokens, the retrieval side's tokens, its wall-clock latency, and its cost from a dated price table. The scorecard SHALL report total tokens, cost and latency divided by the number of correct outcomes, per arm and model.

#### Scenario: Cost per correct answer

- **WHEN** an arm has 300 correct outcomes and a total cost of US$60
- **THEN** the scorecard reports US$0.20 per correct answer for that arm

### Requirement: Statistical method

Each arm and model SHALL be run three times for a published scorecard. Every reported rate MUST carry a 95% bootstrap interval over questions. Arms on the same model MUST be compared with McNemar's exact test on correct-by-majority outcomes, with the IDs of the questions that flipped each way. Each arm MUST report its noise floor: the largest difference in overall accuracy between two of its runs.

#### Scenario: Paired comparison

- **WHEN** the scorecard compares A3 with A2 on the same model
- **THEN** it shows both flip counts, McNemar's p-value and the flipped question IDs

#### Scenario: Fewer than three runs

- **WHEN** an operator builds a scorecard from a run with fewer than three runs per arm
- **THEN** the scorecard is marked not publishable

### Requirement: Missing outputs withhold the headline

An arm and model with more than 5% of conversations missing SHALL get no headline accuracy and no paired comparison. Its row MUST show the missing rate broken down by reason.

#### Scenario: Too many missing

- **WHEN** 6% of an arm's conversations are missing
- **THEN** the scorecard shows that arm's missing rate and reasons in place of its accuracy, and computes no comparison with it

### Requirement: Pre-registered hypotheses

The hypotheses and targets SHALL be committed in `bench/hypotheses.yaml` before the first scored run. Building a publishable scorecard MUST fail unless that commit is an ancestor of the run's SHA and older than the run's start. The scorecard MUST show each hypothesis's result and the hypotheses commit and date.

#### Scenario: Hypotheses written after the run

- **WHEN** `bench/hypotheses.yaml` was last changed in a commit after the run started
- **THEN** building the publishable scorecard fails and names the commit

### Requirement: Keep rule for improvement rows

A change measured as an A4-onward row SHALL be marked as meeting the keep rule only when, on both models against the best previous row, McNemar's test favours it at p < 0.05, its overall accuracy gain exceeds both rows' noise floors, answer and context leaks don't rise, and no question kind's accuracy falls by more than its noise floor.

#### Scenario: Change within noise

- **WHEN** an A4 row's accuracy gain over A3 is smaller than A3's noise floor
- **THEN** the scorecard marks the change as not meeting the keep rule

### Requirement: Question kinds and expected values

Every question in the benchmark's question set SHALL have a `kind` (`lookup`, `calculation`, `unanswerable`, `supersession`, `synonym` or `multi_hop`) and an `expect` block. The harness MUST refuse a question set where any question lacks either, or where a supersession question has no superseded values.

#### Scenario: Question without expected values

- **WHEN** the loaded question set has a question with no `expect` block
- **THEN** the runner exits non-zero before any model call and names the question

### Requirement: Question coverage

The pinned corpus release used for the benchmark SHALL include, besides its lookup and calculation questions, about 60 unanswerable, 40 supersession, 40 synonym or codename, and 30 multi-document questions, and the superseded document versions the supersession questions need. The scorecard SHALL report every arm's outcomes by kind.

#### Scenario: Superseded documents present

- **WHEN** the corpus release is loaded
- **THEN** every supersession question's superseded document version is in the catalogue, with its replacement named in its metadata

#### Scenario: Scorecard by kind

- **WHEN** the scorecard is built
- **THEN** it reports each arm's outcomes separately for every question kind

### Requirement: Published baseline scorecard

The project SHALL publish a baseline scorecard of openCG as it is at the time, for A0, A1, A2, A2b and A3 on Claude Opus 5.5 and gemma4:31b, three runs each, as Markdown and JSON in `bench/scorecards/`. The scorecard MUST name the git SHA, stack configuration hash, corpus version and checksum, models and settings, price-table date and hypotheses commit, and its sanity checks. Its raw results MUST be published so that re-scoring them reproduces the scorecard exactly.

#### Scenario: Reproducing the scorecard

- **WHEN** anyone downloads the published raw results and runs the report command on them
- **THEN** the scorecard produced is identical to the published one

#### Scenario: Sanity checks

- **WHEN** the baseline scorecard is built
- **THEN** it shows that closed-book accuracy on confidential fictional figures is near zero, that plain RAG shows context leaks for `demo-reader`, and the long-context arm's rate of including the answering document
