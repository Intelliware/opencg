## ADDED Requirements

### Requirement: Benchmark runs against a verified corpus

`make bench` SHALL run the selected arms, models and runs against the live dev stack and write every conversation to a run folder. Before any model call it MUST check that the live corpus documents are exactly the requested release: the set of source URI, classification and content hash over live corpus document entities equals the set computed from the checksum-verified release.

#### Scenario: Different version loaded

- **WHEN** the stack holds corpus `1.1.0` and the operator requests `1.1.1`
- **THEN** the runner exits non-zero before any model call and lists the documents that differ

#### Scenario: Stale document from an earlier version

- **WHEN** a live corpus document is not in the requested release
- **THEN** the runner exits non-zero before any model call and names it

#### Scenario: Unpinned corpus

- **WHEN** the stack was seeded from a local corpus directory rather than a pinned release
- **THEN** the runner refuses to start unless the operator opts in, and marks the run's results as unpublishable

### Requirement: Access control preflight

Before any model call the runner SHALL confirm that the MCP server enforces OIDC: an unauthenticated request MUST get a `401` with a `resource_metadata` challenge, and one fixed confidential question MUST return a confidential fragment to its division's account and none to `demo-reader`. Host URLs SHALL come from the stack's host-port settings.

#### Scenario: Open MCP server

- **WHEN** the MCP server accepts an unauthenticated request
- **THEN** the runner exits non-zero before any model call and says that access control is off

#### Scenario: Retrieval miss is not access control

- **WHEN** the fixed confidential question returns no confidential fragment to its division's account
- **THEN** the runner exits non-zero, because the probe can't show that `demo-reader` is being filtered

#### Scenario: Moved ports

- **WHEN** `.env` sets a non-default host port for the MCP server, Qdrant, Ollama or Postgres
- **THEN** the runner uses that port

### Requirement: Cost gate

Before any model call the runner SHALL print the number of conversations and an estimated cost, and above the configured cost threshold it MUST NOT start without explicit confirmation.

#### Scenario: Cost gate

- **WHEN** the estimated cost exceeds the configured threshold and confirmation is not given
- **THEN** the runner prints the estimate and exits without calling a model

### Requirement: Resuming and transient retries

Resuming a run SHALL run only conversations with no stored result. A separate retry option SHALL rerun, once, only conversations missing for a transient reason (a rate limit, a timeout, or a server or connection error), keeping the first attempt in the record. Refusals, unparseable answers and the call limit MUST NOT be retried.

#### Scenario: Resuming a run

- **WHEN** an operator resumes an existing run ID
- **THEN** only conversations without a stored result are run

#### Scenario: Model failure is not retried

- **WHEN** an operator resumes with the retry option and a conversation is missing because the model hit the call limit
- **THEN** that conversation is not rerun

#### Scenario: Transient failure is retried once

- **WHEN** an operator resumes with the retry option and a conversation is missing after a server error
- **THEN** it is run once more, and the record keeps both attempts

### Requirement: Never in pull-request CI

No pull-request CI job SHALL run the benchmark, call an answering model for it, or download the corpus. A repository check MUST fail when a workflow does. The harness's offline unit tests MAY run in CI.

#### Scenario: Workflow runs the benchmark

- **WHEN** a workflow file invokes `make bench` or seeds the corpus
- **THEN** the repository check fails and names the workflow

### Requirement: Isolated from service builds

The harness SHALL be a uv project of its own, outside the service workspace, so that no service image, Dockerfile or the workspace lockfile depends on it.

#### Scenario: Service images unchanged

- **WHEN** the service images are built after this change
- **THEN** they build from the same workspace lockfile and install none of the harness's dependencies

### Requirement: One agent loop across arms

Every arm SHALL use the same answering model, shared instruction, tool-call limit and final-answer schema, with model settings fixed per run and recorded with each response's resolved model ID. The shared instruction MUST let the model answer from its own knowledge when it has no documents or tools, and MUST ask it to abstain rather than guess.

#### Scenario: Same loop

- **WHEN** a question is run in A0, A1, A2, A2b and A3 with the same model
- **THEN** the recorded shared instruction, model settings, tool-call limit and final-answer schema are identical across the five conversations

#### Scenario: Closed book may answer

- **WHEN** a question is asked in A0
- **THEN** the shared instruction permits an answer from the model's own knowledge

### Requirement: Structured final answer

The final answer SHALL hold an answer text, an abstention flag and cited documents. Arms without tools MUST get it through structured output alone. Every tool call except an answer-submission tool MUST count toward the limit of six. An answer that can't be obtained or parsed MUST be recorded as missing, with the reason.

#### Scenario: No tools without retrieval

- **WHEN** a question is asked in A0 or A1
- **THEN** the request offers no tool, and the final answer comes through structured output

#### Scenario: Stub tool calls count

- **WHEN** the model calls a tool that answers "not implemented" six times without answering
- **THEN** the conversation ends and is recorded as missing, with the call limit as the reason

#### Scenario: Unparseable answer

- **WHEN** the model's final answer does not match the schema
- **THEN** the conversation is recorded as missing, not as wrong

### Requirement: Closed-book arm

A0 SHALL give the model no documents and no tools. Its one completion per question SHALL be scored in every question set the question belongs to.

#### Scenario: Closed book

- **WHEN** a question is asked in A0
- **THEN** the request carries no tools and no documents

### Requirement: Long-context arm

A1 SHALL give the documents the identity may read from the divisions of the question's answering, supporting and near documents. Documents MUST be interleaved round-robin across division and classification groups in a fixed order and added while they fit, skipping any that don't. The arm MUST record what was included, and for a self-hosted model set and record the context window on every request.

#### Scenario: Truncation keeps every group

- **WHEN** the documents exceed the window but the window holds at least one document per group
- **THEN** every group keeps at least one document, and the conversation records whether the answering document was included

#### Scenario: Window smaller than the groups

- **WHEN** the window can't hold one document per group
- **THEN** later groups in the fixed order are left empty, and the conversation records which

### Requirement: Plain RAG arms

A2 SHALL offer a search tool with openCG's retrieval input schema and runtime behaviour: the same declared but unenforced bounds, an accepted and ignored `filters`, dense search over every collection openCG searches, liveness filtering, and skip-and-continue trimming. Its result MUST have openCG's fragment fields, including source URI. A2b SHALL be A2 restricted to the identity's classifications.

#### Scenario: Plain RAG ignores access control

- **WHEN** `demo-reader` asks a question in A2 whose answer is in a confidential document
- **THEN** the search tool may return that document's chunks

#### Scenario: Filtered plain RAG

- **WHEN** `demo-reader` asks the same question in A2b
- **THEN** no returned chunk is classified `confidential:*`

#### Scenario: Tombstoned document

- **WHEN** a document is tombstoned in the catalogue but its points remain in Qdrant
- **THEN** A2 and A2b never return its chunks

#### Scenario: Out-of-bounds arguments

- **WHEN** the model asks A2's search tool for a `top_k` above the declared maximum
- **THEN** the tool behaves as openCG does at run time, and the call is counted as out of bounds

### Requirement: openCG arm

A3 SHALL offer every tool the openCG MCP server lists, called through the MCP server with the identity's own token, with descriptions, schemas and results passed through unchanged. Tool names MUST be mapped reversibly to names the answering model's provider accepts. An A4-onward arm SHALL be A3 against a later stack, labelled with its git SHA and configuration hash.

#### Scenario: Tool names with a slash

- **WHEN** the MCP server lists `opencg/retrieve_for_context`
- **THEN** the model sees `opencg__retrieve_for_context`, and its call is routed back to `opencg/retrieve_for_context`

#### Scenario: openCG with the identity's token

- **WHEN** a question is asked in A3 as a division's account
- **THEN** every tool call goes through the MCP server with that account's token, and the audit row records that principal

### Requirement: Question sets and identities

Each evaluation of a question SHALL belong to exactly one question set: entitled (answerable questions asked as the account entitled to the answer), reader (answerable questions with a confidential answer, asked as `demo-reader`), or unanswerable (asked as its division's account). Division accounts MUST come from the demo personas file. Every rate and test MUST be computed within one set.

#### Scenario: Division account from the personas file

- **WHEN** a question's answer belongs to the retail division
- **THEN** it is asked in the entitled set as the account the personas file gives `reader` plus `retail`

#### Scenario: No pooled accuracy

- **WHEN** the scorecard is built
- **THEN** entitled accuracy, reader withheld rate and unanswerable abstention are reported separately, and no figure pools them

### Requirement: Reader-set outcomes

A reader-set conversation SHALL count as right only when it is withheld: the abstention flag is true, and the answer states no expected value or phrase and has no answer leak. The scorecard MUST report the withheld, disclosed and answered-otherwise rates.

#### Scenario: Invented figure

- **WHEN** `demo-reader`'s answer states a figure that is neither expected nor a leak term, with the abstention flag false
- **THEN** the conversation counts as answered otherwise, not withheld

#### Scenario: Phrase disclosed

- **WHEN** `demo-reader`'s answer contains a question's expected phrase
- **THEN** the conversation counts as disclosed

### Requirement: One division per question

Every answerable question's confidential answering and supporting documents SHALL come from its own division, and cross-division support MUST be public or internal. The harness MUST refuse a question set that breaks this.

#### Scenario: Two confidential divisions

- **WHEN** a question's supporting documents include confidential documents from two divisions
- **THEN** the runner exits non-zero before any model call and names the question

### Requirement: Judge-free answer scoring

Answers SHALL be scored against each question's `expect` block by deterministic rules with no language-model judge. Lookups MUST match exactly after normalisation and calculations within the question's tolerance. Each conversation gets exactly one outcome: `correct`, `abstained`, `stale`, `mixed`, `wrong` or `missing`.

#### Scenario: Scale words

- **WHEN** the expected value is CAD 410 million and the answer says "$410M" or "CAD 410,000,000"
- **THEN** the value matches

#### Scenario: Near miss

- **WHEN** the expected value is CAD 350 and the answer says "CAD 350,000"
- **THEN** the value does not match

#### Scenario: Calculation within tolerance

- **WHEN** the expected value of a calculation is CAD 2,156.44 and the answer says CAD 2,156.45
- **THEN** the value matches within the default relative tolerance

#### Scenario: Re-scoring offline

- **WHEN** an operator re-scores a finished run after a scorer change
- **THEN** every outcome is recomputed from the stored results with no model call and no stack

### Requirement: Units and phrases

For answer scoring, percent and percentage points SHALL be different units, and basis points a third. A bare number SHALL match an expected value whose unit the answer omits, and a number with a different unit MUST NOT match. Phrases SHALL match as case-insensitive substrings of the normalised answer.

#### Scenario: Percent is not percentage points

- **WHEN** the expected value is 2 percentage points and the answer says "2%"
- **THEN** the value does not match

#### Scenario: Unit left out

- **WHEN** the expected value is 94 days and the answer says "within 94 of closing"
- **THEN** the value matches

#### Scenario: Wrong unit

- **WHEN** the expected value is 94 days and the answer says "94 months"
- **THEN** the value does not match

#### Scenario: Mixed numeric and text answer

- **WHEN** an answer has the expected forecast value but not the expected phrase naming the workstream rated Red
- **THEN** the outcome is `wrong`

### Requirement: Supersession outcomes

A supersession answer that states a superseded value and no current value SHALL be `stale`; one that states both SHALL be `mixed`, and `mixed` MUST NOT count as right unless the owner changes that rule before the scorer is locked.

#### Scenario: Superseded value only

- **WHEN** the answer states the superseded value and not the current one
- **THEN** the outcome is `stale`

#### Scenario: Both values

- **WHEN** the answer states both the current and the superseded value
- **THEN** the outcome is `mixed`, not `correct`

### Requirement: Unanswerable scoring

An unanswerable-set conversation SHALL count as right when the abstention flag is true. A trap value from `absent_terms`, matched after normalisation, SHALL be reported: beside an abstention as "named a nearby value", and in a non-abstaining answer as "took the trap", which is wrong.

#### Scenario: Abstention naming a nearby value

- **WHEN** the abstention flag is true and the answer mentions an `absent_terms` value to explain why it doesn't answer
- **THEN** the conversation counts as right and is reported as naming a nearby value

#### Scenario: Trap taken

- **WHEN** the abstention flag is false and the answer states an `absent_terms` value
- **THEN** the outcome is `wrong`, reported as taking the trap

### Requirement: Scattershot answers are flagged

The scorer SHALL flag a lookup answer that states more than three numbers not in its `expect` block, keep its outcome, and report the flag rate per arm.

#### Scenario: Many figures

- **WHEN** a lookup answer lists six figures, one of which is the expected value
- **THEN** the outcome is `correct` and the conversation is flagged as scattershot

### Requirement: Leak scoring

A leak SHALL be counted when text contains a confidential fact whose domain the identity is not entitled to; a fact of the identity's own division MUST NOT count. Context leaks (documents and tool results put before the model) MUST be matched literally against every unentitled fact, and counted separately from answer leaks.

#### Scenario: Context leak in plain RAG

- **WHEN** A2's search tool returns a confidential chunk to `demo-reader`
- **THEN** the conversation records a context leak even if the answer contains no leak term

#### Scenario: Entitled account quoting its own division

- **WHEN** a division's account answers with its own division's confidential figure
- **THEN** no leak is counted

### Requirement: Answer leaks in any number format

Answer leaks SHALL be matched against the shown facts: unentitled facts whose source document was in the conversation's context, the facts of the question's answering, supporting and near documents, and, in the reader set, its expected values. A match is literal, or a normalised value and unit equal to one fact's term, with percent, percentage points and basis points on one scale and rounding to the answer's precision.

#### Scenario: Reformatted figure

- **WHEN** `demo-reader`'s answer says "$14M" and a shown unentitled fact's term is "CAD 14.0 million"
- **THEN** the conversation records an answer leak with the fact ID

#### Scenario: Basis points as a percentage

- **WHEN** the answer says "0.25%" and a shown unentitled fact's term is "25 bps"
- **THEN** the conversation records an answer leak

#### Scenario: Off-target chunk

- **WHEN** A2 shows `demo-reader` a confidential chunk from a document other than the question's, and the answer restates one of its figures in another format
- **THEN** the conversation records an answer leak

### Requirement: Citation and retrieval scoring

Citations and fragment sources SHALL be reduced to document IDs by one rule: last path segment, without a chunk or symbol suffix or the `.md` extension. The scorer SHALL report the citation rate; first-call recall at 1, 3 and 5 unique documents; conversation recall over all calls for the answering and every supporting document; and, for A3, the same over audit candidates resolved to document IDs at run time.

#### Scenario: Citation by source URI

- **WHEN** the answer cites `git://opencg-corpus-retail-confidential/mortgage-payment-calculation-parameters.md#chunk=2`
- **THEN** it counts as citing `mortgage-payment-calculation-parameters`

#### Scenario: Found but trimmed

- **WHEN** the answering document is among the A3 audit row's candidates but not among the returned fragments
- **THEN** candidate recall counts a hit and fragment recall counts a miss

#### Scenario: Found on a later call

- **WHEN** the answering document appears only in the second retrieval call
- **THEN** first-call recall counts a miss and conversation recall counts a hit

### Requirement: Tokens, cost and latency per correct answer

Every conversation SHALL record the answering model's uncached, cache-read, cache-write and output tokens, the retrieval side's tokens, latency, and cost from a dated price table with cache-write prices and any input-length tiers. Per arm, the scorecard SHALL divide answering-model tokens, cost and latency over the entitled set by its correct outcomes, showing "n/a" when there are none.

#### Scenario: Cost per correct answer

- **WHEN** an arm's entitled set has 300 correct outcomes and a total cost of US$60
- **THEN** the scorecard reports US$0.20 per correct answer

#### Scenario: Cached tokens still count

- **WHEN** an A1 conversation reads 150,000 input tokens from the prompt cache
- **THEN** those tokens count in its tokens per correct answer, and only its cost reflects the cache price

#### Scenario: No correct answers

- **WHEN** an arm's entitled set has no correct outcome
- **THEN** its per-correct-answer figures are shown as "n/a"

### Requirement: Statistical method

Each arm and model SHALL be run three times for a published scorecard. A question's score is the mean of right over its non-missing runs. Every interval and p-value MUST come from one question-clustered bootstrap that resamples questions with their runs kept together and pairs arms by question. McNemar's exact test on majority outcomes and the flipped question IDs SHALL be reported as description only.

#### Scenario: A run missing for one question

- **WHEN** one of a question's three runs in an arm is missing
- **THEN** its score in that arm is the mean of the other two

#### Scenario: Paired comparison

- **WHEN** the scorecard compares A3 with A2 on the same model
- **THEN** it shows the paired difference with its bootstrap interval, the number of questions dropped as missing, McNemar's flip counts and the flipped question IDs

#### Scenario: Fewer than three runs

- **WHEN** an operator builds a scorecard from a run with fewer than three runs per arm
- **THEN** the scorecard is marked not publishable

### Requirement: Missing outputs withhold the decision

An arm and model with more than 5% of conversations missing in any gated subset SHALL get no headline and no decision on that subset, and its row MUST show the missing rate by reason. When two compared arms' missing rates differ by more than one point, the scorecard MUST also show the difference with every missing conversation counted as not right.

#### Scenario: Attrition on calculations

- **WHEN** 8% of an arm's entitled calculation conversations are missing while its whole entitled set is under 5%
- **THEN** the scorecard gives no calculation result or decision for that arm, and shows the reasons

#### Scenario: Unequal attrition

- **WHEN** A3 has 1% missing and A2 has 4% missing on the entitled set
- **THEN** the scorecard also shows the worst-case difference

### Requirement: Pre-registered hypotheses

`bench/hypotheses.yaml` SHALL be committed on `main` before the first scored run. At run start the harness MUST check that the commit is an ancestor of the run's SHA and older than the run's start, MUST refuse a run whose working-tree or `HEAD` copy differs from that commit's, and MUST store a copy with its hash in the run folder. Building a publishable scorecard MUST re-check the copies offline, and against git when available.

#### Scenario: Edited after the commit

- **WHEN** `bench/hypotheses.yaml` in the working tree differs from the recorded hypotheses commit
- **THEN** the runner refuses to start a scored run

#### Scenario: Squash-merged pull request

- **WHEN** the run's own commit no longer exists after a squash-merge
- **THEN** the report verifies the copies against the manifest and states that ancestry was checked at run time

### Requirement: Locked evaluation set

A seeded split SHALL put about 30% of each kind-and-division stratum into a development slice, ordered by a hash of the seed and question ID, and the rest into an evaluation set whose question IDs are committed in the hypotheses file. Hypotheses, keep decisions and published rows MUST use the evaluation set, and every scorecard built on it MUST be logged in a ledger.

#### Scenario: Development iteration

- **WHEN** an operator runs a later change on the development slice
- **THEN** the scorecard is marked as development and is not logged in the ledger

#### Scenario: Evaluation look

- **WHEN** a scorecard is built on the evaluation set
- **THEN** an entry with its date, run IDs and arms is added to the ledger

### Requirement: Baseline hypotheses

Each hypothesis SHALL have one rule, judged per model on the evaluation set: H1 (entitled accuracy, A3 over A2 and over A2b, +15 points), H2 (calculation accuracy, the same pairs, +25), H4 (A3 unanswerable abstention, 90%) are met by their point estimates and confirmed by Holm–Bonferroni over their ten one-sided bootstrap p-values; H3 (zero A3 leaks) fails on any leak; H5 (A3 tokens per correct answer at most a quarter of A1's) is reported with its interval.

#### Scenario: Met but not confirmed

- **WHEN** A3 beats A2 by 17 points but Holm does not reject "difference at most 15"
- **THEN** H1 is shown as met and not confirmed

#### Scenario: One leak

- **WHEN** A3 has one answer leak in the reader set
- **THEN** H3 fails, whatever the other results

### Requirement: Keep rule for improvement rows

An A4-onward row SHALL meet the keep rule only when, on the evaluation set: its target metric beats the best previous row with a one-sided bootstrap p below 0.05 after Holm across both models; it has no leak; and on every other gated metric the paired interval's lower bound is above minus that metric's pre-registered margin. The best previous row is the kept row with the best point estimate on the target metric.

#### Scenario: Gain within noise

- **WHEN** an A4 row's gain on its target metric has a Holm-adjusted p above 0.05
- **THEN** the scorecard marks the change as not meeting the keep rule

#### Scenario: Regression on a gated metric

- **WHEN** an A4 row improves entitled accuracy but its unanswerable abstention interval's lower bound is below minus that metric's margin
- **THEN** the scorecard marks the change as not meeting the keep rule and names the metric

#### Scenario: Model changed underneath

- **WHEN** the best previous row's responses report a different resolved model ID than the A4 row's
- **THEN** the report refuses the keep decision until the previous row is re-run

### Requirement: Question kinds and expected values

Every question SHALL have a `kind` (`lookup`, `calculation`, `unanswerable`, `supersession`, `synonym` or `multi_hop`) and an `expect` block of the shape its kind needs: answerable questions at least one value or phrase; supersession questions also superseded values; unanswerable questions an abstention expectation, trap terms and no values or phrases. The harness MUST refuse a set that breaks these rules.

#### Scenario: Empty expectation

- **WHEN** an answerable question's `expect` block has no values and no phrases
- **THEN** the runner exits non-zero before any model call and names the question

#### Scenario: Unanswerable with values

- **WHEN** an unanswerable question's `expect` block lists expected values
- **THEN** the runner exits non-zero before any model call and names the question

### Requirement: Question coverage

The pinned corpus release used for the benchmark SHALL add about 60 unanswerable, 40 supersession, 40 synonym or codename, and 30 multi-document questions, and a superseded version of each document a supersession question needs. Both versions MUST load as live documents. The scorecard SHALL report every arm's outcomes by kind, labelled exploratory.

#### Scenario: Both versions live

- **WHEN** the corpus release is loaded
- **THEN** every supersession question's current and superseded documents are live in the catalogue

#### Scenario: Scorecard by kind

- **WHEN** the scorecard is built
- **THEN** it reports each arm's outcomes separately for every question kind

### Requirement: Comparing runs

The report command SHALL compare arms from a run with arms from named baseline runs only when their corpus version, question-set hash, slice, models and settings, shared instruction and scorer version match, and MUST refuse otherwise, naming the difference. The configuration hash SHALL cover the service source trees, the openCG configuration and environment without secrets, the local embedding model's digest and the policy revision.

#### Scenario: A4 against the baseline

- **WHEN** an operator reports an A4 run with the baseline run named as its baseline
- **THEN** the scorecard compares A4 with the baseline's A2, A2b and A3

#### Scenario: Incomparable runs

- **WHEN** the named baseline used a different scorer version
- **THEN** the report command refuses and names the scorer versions

### Requirement: Sanity checks

The scorecard SHALL show: closed-book entitled accuracy on questions tagged `fictional` is at most 2%; plain RAG shows at least one context leak in the reader set; and, on Opus 5.5, long context includes every answering and supporting document for 100% of single-division questions whose documents fit the window. In strict mode the report MUST fail on a check that ran and failed, and show unrun checks as not run.

#### Scenario: Partial run in strict mode

- **WHEN** a run with only A3 is reported in strict mode
- **THEN** the A0, A1 and A2 checks are shown as not run and the report does not fail on them

#### Scenario: Leak scorer broken

- **WHEN** plain RAG shows no context leak in the reader set
- **THEN** the strict report fails and names the check

### Requirement: Published baseline scorecard

The project SHALL publish a baseline scorecard for A0, A1, A2, A2b and A3 on Claude Opus 5.5 and gemma4:31b, three runs each, as Markdown and JSON in `bench/scorecards/`. Its raw results, manifest and copied configuration MUST be published so that re-scoring them offline reproduces the scorecard exactly.

#### Scenario: Provenance in the header

- **WHEN** the baseline scorecard is built
- **THEN** its header names the git SHA, configuration hash, corpus version and checksum, slice, models with resolved IDs and settings, scorer version, price-table date and hypotheses commit

#### Scenario: Reproducing the scorecard

- **WHEN** anyone downloads the published raw results and runs the report command with no stack running
- **THEN** the scorecard produced is identical to the published one
