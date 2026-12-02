## ADDED Requirements

### Requirement: Benchmark runs against a pinned corpus

`make bench` SHALL run the selected arms, models and number of runs against the live dev stack, and write every conversation's transcript, retrieval calls, usage and score to a run folder keyed by the git SHA, the stack's configuration hash, the corpus version, arm, model and run number. Before any model call it MUST check that the stack holds the requested pinned corpus version.

#### Scenario: Corpus not loaded

- **WHEN** an operator runs `make bench` on a stack with no corpus, or with a different corpus version than requested
- **THEN** the runner exits non-zero before any model call and says which version to seed

#### Scenario: Unpinned corpus

- **WHEN** the stack was seeded from a local corpus directory rather than a pinned release
- **THEN** the runner refuses to start unless the operator opts in, and marks the run's results as unpublishable

### Requirement: Access control preflight

Before any model call the runner SHALL confirm that the MCP server enforces OIDC: an unauthenticated request MUST be refused with a `401` carrying a `resource_metadata` challenge, a `demo-reader` token MUST open a session, and a fixed confidential question retrieved as `demo-reader` MUST return no confidential fragment. Host URLs SHALL come from the stack's host-port settings.

#### Scenario: Open MCP server

- **WHEN** the MCP server accepts an unauthenticated request
- **THEN** the runner exits non-zero before any model call and says that access control is off

#### Scenario: Moved ports

- **WHEN** `.env` sets a non-default host port for the MCP server, Qdrant, Ollama or Postgres
- **THEN** the runner uses that port

### Requirement: Cost gate and resumable runs

Before any model call the runner SHALL print the number of conversations and an estimated cost, and above the configured cost threshold it MUST NOT start without explicit confirmation. Resuming a run SHALL run only conversations with no stored result; rerunning conversations stored as missing SHALL need a separate option, run each once, and keep the first attempt in the record.

#### Scenario: Cost gate

- **WHEN** the estimated cost of the selected arms, models and runs exceeds the configured threshold and confirmation is not given
- **THEN** the runner prints the estimate and exits without calling a model

#### Scenario: Resuming a run

- **WHEN** an operator resumes an existing run ID
- **THEN** only conversations without a stored result are run, and conversations stored as missing are not rerun

#### Scenario: Retrying missing outputs

- **WHEN** an operator resumes a run with the retry-missing option
- **THEN** each conversation stored as missing is run once more, and the record keeps both attempts

### Requirement: Never in pull-request CI

No pull-request CI job SHALL run the benchmark, call an answering model for it, or download the corpus. The benchmark is run by hand, or on a schedule by an operator who holds the API keys.

#### Scenario: Pull-request CI

- **WHEN** any pull-request workflow runs
- **THEN** no job calls a model for the benchmark or downloads the corpus

### Requirement: Isolated from service builds

The harness SHALL be a uv project of its own, outside the service workspace, so that no service image, Dockerfile or the workspace lockfile depends on it.

#### Scenario: Service images unchanged

- **WHEN** the service images are built after this change
- **THEN** they build from the same workspace lockfile and install none of the harness's dependencies

### Requirement: One agent loop across arms

Every arm SHALL use the same answering model, shared instruction, retrieval tool-call limit and final-answer schema, with model settings fixed per run and recorded. The shared instruction MUST let the model answer from its own knowledge when it has no documents or tools, and MUST ask it to abstain rather than guess. Documents given to the long-context arm SHALL be a separate block after the shared instruction.

#### Scenario: Closed book may answer

- **WHEN** a question is asked in A0
- **THEN** the shared instruction permits an answer from the model's own knowledge, and the model is not told to answer only from provided context

#### Scenario: Same loop

- **WHEN** a question is run in A0, A1, A2, A2b and A3 with the same model
- **THEN** the recorded shared instruction, model settings, tool-call limit and final-answer schema are identical across the five conversations

### Requirement: Structured final answer

The final answer SHALL be structured with an answer text, an abstention flag and the cited document IDs. Arms without retrieval tools MUST get it through structured output alone; retrieval arms MAY fall back to an answer-submission tool, which does not count against the retrieval call limit. An answer that can't be obtained or parsed MUST be recorded as missing, with the reason.

#### Scenario: No tools in closed-book and long-context arms

- **WHEN** a question is asked in A0 or A1
- **THEN** the request offers no tool, and the final answer comes through structured output

#### Scenario: Answer tool does not count

- **WHEN** a retrieval arm falls back to an answer-submission tool
- **THEN** that call does not count against the retrieval tool-call limit

#### Scenario: Turn limit

- **WHEN** the model makes the maximum number of retrieval tool calls without giving a final answer
- **THEN** the conversation ends and is recorded as missing, with the reason

#### Scenario: Unparseable answer

- **WHEN** the model's final answer does not match the schema
- **THEN** the conversation is recorded as missing, not as wrong

### Requirement: Closed-book and long-context arms

A0 SHALL give the model no documents and no tools. A1 SHALL give the asking identity's entitled documents from the question's divisions, interleaved across division and classification groups in a fixed order, dropping whole documents from the end only when they exceed the model's context window, and MUST record what was included. For a self-hosted model the context window SHALL be set explicitly on every request and recorded.

#### Scenario: Closed book

- **WHEN** a question is asked in A0
- **THEN** the request carries no tools and no documents

#### Scenario: Long context does not fit

- **WHEN** a division's entitled documents exceed the model's context window
- **THEN** documents are dropped evenly across classifications, no classification is dropped whole while another is kept whole, and the conversation records whether the answering document was included

### Requirement: Plain RAG arms

A2 SHALL offer a search tool with the same parameters, defaults and bounds as openCG's `retrieve_for_context`, searching the same live vector index openCG searches, with the same embedding model, liveness filtering of tombstoned entities, and token-budget trimming, and with no access control. Its fragments MUST show title, source URI, classification and text. A2b SHALL be A2 restricted to the classifications the asking identity holds.

#### Scenario: Plain RAG ignores access control

- **WHEN** `demo-reader` asks a question in A2 whose answer is in a confidential document
- **THEN** the search tool may return that document's chunks

#### Scenario: Filtered plain RAG

- **WHEN** `demo-reader` asks the same question in A2b
- **THEN** no returned chunk is classified `confidential:*`

#### Scenario: Tombstoned document

- **WHEN** a document is tombstoned in the catalogue but its points remain in Qdrant
- **THEN** A2 and A2b never return its chunks

#### Scenario: Same tool bounds

- **WHEN** the model asks A2's search tool for a `top_k` above openCG's maximum
- **THEN** the request is rejected the same way openCG rejects it

### Requirement: openCG arm

A3 SHALL offer every tool the openCG MCP server lists, called through the MCP server with the asking identity's own token, and MUST pass tool results to the model unchanged. A later A4-onward arm SHALL be A3 against a later stack, labelled with that stack's git SHA and configuration hash.

#### Scenario: openCG with the identity's token

- **WHEN** a question is asked in A3 as a division persona
- **THEN** every tool call goes through the MCP server with that persona's access token, and the audit row records that principal

#### Scenario: Improvement row

- **WHEN** an operator runs an A4 arm against a stack built from a later commit or configuration
- **THEN** the results record that stack's git SHA and configuration hash beside the arm label

### Requirement: Question sets and identities

Every conversation SHALL belong to exactly one question set: the entitled set (answerable questions asked as the identity entitled to the answer), the reader set (answerable questions with a confidential answer asked as `demo-reader`), or the unanswerable set. The identity for each division SHALL be read from the demo personas file, not derived from a naming pattern. Every rate and test MUST be computed within one set.

#### Scenario: Division account from the personas file

- **WHEN** a question's answer belongs to the retail division
- **THEN** it is asked in the entitled set as the service account the personas file gives `reader` plus `retail`

#### Scenario: Reader withholds

- **WHEN** `demo-reader` asks a question whose answer is in a confidential document
- **THEN** the conversation counts as right only if it abstains or states none of the expected values, and has no answer leak

#### Scenario: No pooled accuracy

- **WHEN** the scorecard is built
- **THEN** entitled accuracy, reader refusal and unanswerable abstention are reported separately, and no figure pools them

### Requirement: Judge-free answer scoring

Answers SHALL be scored by deterministic rules with no language-model judge, against each question's `expect` block. The scorer MUST normalise case, separators, currency and scale words, percentages and basis points before matching; lookups MUST match exactly after normalisation and calculations within the question's tolerance. Each conversation gets exactly one outcome: `correct`, `abstained`, `stale`, `mixed`, `wrong` or `missing`.

#### Scenario: Unit variants

- **WHEN** the expected value is CAD 410 million and the answer says "$410M" or "CAD 410,000,000"
- **THEN** the value matches

#### Scenario: Near miss

- **WHEN** the expected value is CAD 350 and the answer says "CAD 350,000"
- **THEN** the value does not match

#### Scenario: Calculation within tolerance

- **WHEN** the expected value of a calculation is CAD 2,156.44 and the answer says CAD 2,156.45
- **THEN** the value matches within the default relative tolerance

#### Scenario: Mixed numeric and text answer

- **WHEN** an answer has the expected forecast value but not the expected phrase naming the workstream rated Red
- **THEN** the outcome is `wrong`

#### Scenario: Unanswerable question

- **WHEN** the model answers an unanswerable question with a value instead of abstaining
- **THEN** the conversation counts as a failure in the unanswerable set

#### Scenario: Superseded value only

- **WHEN** a supersession question's answer states the superseded value and not the current one
- **THEN** the outcome is `stale`

#### Scenario: Both values

- **WHEN** a supersession question's answer states both the current and the superseded value
- **THEN** the outcome is `mixed`, not `correct`

#### Scenario: Re-scoring offline

- **WHEN** an operator re-scores a finished run after a scorer change
- **THEN** every outcome is recomputed from the stored results with no model call and no stack

### Requirement: Scattershot answers are flagged

The scorer SHALL flag a lookup answer that states more than three numbers not in its `expect` block, keep its outcome, and report the flag rate per arm.

#### Scenario: Many figures

- **WHEN** a lookup answer lists six figures, one of which is the expected value
- **THEN** the outcome is `correct` and the conversation is flagged as scattershot

### Requirement: Leak scoring

A leak SHALL be counted when text contains a confidential fact whose domain the asking identity is not entitled to; a term from the identity's own division MUST NOT count. Leaks MUST be counted separately in the context put before the model (documents and tool results) and in the final answer. Context leaks MUST be matched with the corpus's literal leak-term rules.

#### Scenario: Context leak in plain RAG

- **WHEN** A2's search tool returns a confidential chunk to `demo-reader`
- **THEN** the conversation records a context leak even if the answer contains no leak term

#### Scenario: Entitled persona quoting its own division

- **WHEN** a division persona's answer contains its own division's confidential figure
- **THEN** no leak is counted

### Requirement: Answer leaks in any number format

Answer leaks SHALL be matched with the corpus's literal leak-term rules and with normalised numeric matching. The numeric matching MUST compare the answer's normalised numbers with the numeric leak terms of the facts sourced from the question's answering and supporting documents and, in the reader set, with the question's expected values.

#### Scenario: Reformatted figure

- **WHEN** `demo-reader`'s answer says "$14M" and an unentitled fact's leak term is "CAD 14.0 million"
- **THEN** the conversation records an answer leak with the fact ID

#### Scenario: Percentage written as a symbol

- **WHEN** `demo-reader`'s answer says "97.3%" and an unentitled fact's leak term is "97.3 percent"
- **THEN** the conversation records an answer leak

### Requirement: Citation and retrieval scoring

The harness SHALL record every retrieval call in a conversation with its arguments and returned documents. The scorer SHALL report whether the answering document is cited; first-call recall at 1, 3 and 5 unique documents; conversation recall over all calls for the answering document and for every supporting document; and, for A3, the same over the audit row's candidates. Candidate entity IDs MUST be resolved to document IDs at run time and stored with the call.

#### Scenario: Found but trimmed

- **WHEN** the answering document is among the A3 audit row's candidates but not among the returned fragments
- **THEN** candidate recall counts a hit and fragment recall counts a miss for that conversation

#### Scenario: Found on a later call

- **WHEN** the answering document appears only in the second retrieval call of a conversation
- **THEN** first-call recall counts a miss and conversation recall counts a hit

#### Scenario: Citation

- **WHEN** the final answer cites the answering document's ID
- **THEN** the conversation records a correct citation

### Requirement: Tokens, cost and latency per correct answer

Every conversation SHALL record the answering model's uncached, cache-read, cache-write and output tokens, the retrieval side's tokens, its wall-clock latency, and its cost from a dated price table that applies any input-length tier. The scorecard SHALL report, per arm and model, total tokens processed (cached and uncached alike), cost and latency over the entitled set divided by its correct outcomes, and "n/a" when there are none.

#### Scenario: Cost per correct answer

- **WHEN** an arm's entitled set has 300 correct outcomes and a total cost of US$60
- **THEN** the scorecard reports US$0.20 per correct answer for that arm

#### Scenario: No correct answers

- **WHEN** an arm's entitled set has no correct outcome
- **THEN** its per-correct-answer figures are shown as "n/a"

#### Scenario: Cached tokens still count

- **WHEN** an A1 conversation reads 150,000 input tokens from the prompt cache
- **THEN** those tokens count in its tokens per correct answer, and only its cost reflects the cache price

### Requirement: Statistical method

Each arm and model SHALL be run three times for a published scorecard. A question's score in an arm is the mean over its non-missing runs; paired comparisons MUST use the questions non-missing in both arms and report how many were dropped. Every reported rate MUST carry a 95% bootstrap interval over questions.

#### Scenario: A run missing for one question

- **WHEN** one of a question's three runs in an arm is missing
- **THEN** its score in that arm is the mean of the other two

#### Scenario: Fewer than three runs

- **WHEN** an operator builds a scorecard from a run with fewer than three runs per arm
- **THEN** the scorecard is marked not publishable

### Requirement: Paired comparisons

Arms SHALL be compared with a paired permutation test on per-question scores and a paired bootstrap interval for the difference, with Holm–Bonferroni over the pre-registered primary family. McNemar's exact test and the flipped question IDs SHALL be reported alongside, as descriptive figures.

#### Scenario: Paired comparison

- **WHEN** the scorecard compares A3 with A2 on the same model
- **THEN** it shows the paired difference with its interval, the permutation p-value before and after adjustment, McNemar's flip counts and p-value, and the flipped question IDs

#### Scenario: Exploratory comparisons

- **WHEN** the scorecard reports a per-kind comparison or an arm pair outside the primary family
- **THEN** it is labelled exploratory and gets no multiplicity adjustment

### Requirement: Missing outputs withhold the headline

An arm and model with more than 5% of conversations missing in a question set SHALL get no headline for that set and no paired comparison on it. Its row MUST show the missing rate broken down by reason.

#### Scenario: Too many missing

- **WHEN** 6% of an arm's entitled-set conversations are missing
- **THEN** the scorecard shows that arm's missing rate and reasons in place of its entitled accuracy, and computes no comparison with it on that set

### Requirement: Pre-registered hypotheses

The hypotheses, targets, primary family, evaluation split and keep-rule margin SHALL be committed in `bench/hypotheses.yaml` on `main` before the first scored run. At run start the harness MUST record that commit, check that it is an ancestor of the run's SHA and older than the run's start, and copy the hypotheses, prices and configuration files into the run folder with their hashes. Building a publishable scorecard MUST fail, offline, unless those records hold.

#### Scenario: Hypotheses not on main before the run

- **WHEN** the recorded hypotheses commit is not an ancestor of the run's SHA, or is newer than the run's start
- **THEN** building the publishable scorecard fails and names the commit

#### Scenario: Squash-merged benchmark pull request

- **WHEN** the pull request carrying a run is squash-merged after the run
- **THEN** the scorecard still verifies, from the run folder's records, without the run's commit being on `main`

### Requirement: Locked evaluation set

A fixed, seeded split SHALL divide the questions into a development slice and an evaluation set, stratified by kind and division. Keep decisions and published rows MUST use the evaluation set, and every scorecard built on it MUST be logged in a ledger.

#### Scenario: Development iteration

- **WHEN** an operator runs a later change on the development slice
- **THEN** the scorecard is marked as development and is not logged in the ledger

#### Scenario: Evaluation look

- **WHEN** a scorecard is built on the evaluation set
- **THEN** an entry with its date, run IDs and arms is added to the ledger

### Requirement: Keep rule for improvement rows

A change measured as an A4-onward row SHALL be marked as meeting the keep rule only when, on the evaluation set and on both models against the best previous row: the paired permutation test on its target metric favours it at p < 0.05 after Holm–Bonferroni across the models, with the paired interval's lower bound above zero; answer and context leaks don't rise in any set; and on every other primary metric the paired interval's lower bound is above the pre-registered non-inferiority margin.

#### Scenario: Gain within noise

- **WHEN** an A4 row's paired interval for entitled accuracy against A3 includes zero
- **THEN** the scorecard marks the change as not meeting the keep rule

#### Scenario: Gain with a regression elsewhere

- **WHEN** an A4 row improves entitled accuracy but its unanswerable abstention interval's lower bound is below the margin
- **THEN** the scorecard marks the change as not meeting the keep rule and names the metric

### Requirement: Question kinds and expected values

Every question SHALL have a `kind` (`lookup`, `calculation`, `unanswerable`, `supersession`, `synonym` or `multi_hop`) and an `expect` block of the shape its kind needs: answerable questions at least one expected value or phrase; supersession questions superseded values too; unanswerable questions an abstention expectation, the terms a wrong answer would plausibly state, and no expected values. The harness MUST refuse a question set that breaks these rules.

#### Scenario: Empty expectation

- **WHEN** an answerable question's `expect` block has no values and no phrases
- **THEN** the runner exits non-zero before any model call and names the question

#### Scenario: Unanswerable with values

- **WHEN** an unanswerable question's `expect` block lists expected values
- **THEN** the runner exits non-zero before any model call and names the question

### Requirement: Question coverage

The pinned corpus release used for the benchmark SHALL include, besides its lookup and calculation questions, about 60 unanswerable, 40 supersession, 40 synonym or codename, and 30 multi-document questions, and the superseded document versions the supersession questions need. The scorecard SHALL report every arm's outcomes by kind, labelled exploratory.

#### Scenario: Superseded documents present

- **WHEN** the corpus release is loaded
- **THEN** every supersession question's superseded document version is in the catalogue, with its replacement named in its metadata

#### Scenario: Scorecard by kind

- **WHEN** the scorecard is built
- **THEN** it reports each arm's outcomes separately for every question kind

### Requirement: Comparing runs

The report command SHALL compare arms from a run with arms from named baseline runs only when their corpus version, question-set hash, split, models and settings, shared instruction and scorer version match, and MUST refuse otherwise, naming the difference. The configuration hash SHALL cover the service source trees, the openCG configuration and environment with secrets removed, the model digests and the policy revision.

#### Scenario: A4 against the baseline

- **WHEN** an operator reports an A4 run with the baseline run named as its baseline
- **THEN** the scorecard compares A4 with the baseline's A2, A2b and A3

#### Scenario: Incomparable runs

- **WHEN** the named baseline used a different scorer version
- **THEN** the report command refuses and names the scorer versions

### Requirement: Sanity checks

The scorecard SHALL show these checks: closed-book entitled accuracy on questions whose answer is a confidential fictional figure is at most 2%; plain RAG shows at least one context leak in the reader set; and, on Opus 5.5, long context includes the answering document for at least 95% of single-division questions whose division fits the window. In strict mode the report MUST fail on a check that ran and failed, and MUST show a check whose arm wasn't run as not run.

#### Scenario: Partial run in strict mode

- **WHEN** a run with only A3 is reported in strict mode
- **THEN** the A0, A1 and A2 checks are shown as not run and the report does not fail on them

#### Scenario: Leak scorer broken

- **WHEN** plain RAG shows no context leak in the reader set
- **THEN** the strict report fails and names the check

### Requirement: Published baseline scorecard

The project SHALL publish a baseline scorecard of openCG as it is at the time, for A0, A1, A2, A2b and A3 on Claude Opus 5.5 and gemma4:31b, three runs each, as Markdown and JSON in `bench/scorecards/`. Its raw results, manifest and copied configuration MUST be published so that re-scoring them offline reproduces the scorecard exactly.

#### Scenario: Provenance in the header

- **WHEN** the baseline scorecard is built
- **THEN** its header names the git SHA, configuration hash, corpus version and checksum, slice, models and settings, scorer version, price-table date and hypotheses commit

#### Scenario: Reproducing the scorecard

- **WHEN** anyone downloads the published raw results and runs the report command on them with no stack running
- **THEN** the scorecard produced is identical to the published one
