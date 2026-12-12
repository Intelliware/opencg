## ADDED Requirements

### Requirement: Benchmark runs against a verified document universe

Before any model call, the runner SHALL check that the live documents are exactly the requested corpus release plus the committed showcase packs: the set of source URI, classification and content hash over live document entities under each prefix MUST equal the expected set, and no live document may exist outside those prefixes. A run failing this MAY continue only with an explicit opt-in, and is then unpublishable.

#### Scenario: Different version loaded

- **WHEN** the stack holds corpus `1.1.0` and the operator requests `1.1.1`
- **THEN** the runner exits non-zero before any model call and lists the documents that differ

#### Scenario: Stray document

- **WHEN** a live document exists outside the corpus and pack prefixes, such as a cookbook ingested by the quickstart
- **THEN** the runner exits non-zero before any model call and names it

#### Scenario: Unpinned corpus

- **WHEN** the stack was seeded from a local corpus directory and the operator opts in
- **THEN** the run proceeds and its results are marked unpublishable

### Requirement: Access control preflight

Before any model call the runner SHALL confirm that the MCP server enforces OIDC: an unauthenticated request MUST get a `401` with a `resource_metadata` challenge, and one fixed confidential question MUST return a confidential fragment to its division's account and none to `demo-reader`. Host URLs SHALL come from the stack's host-port settings.

#### Scenario: Open MCP server

- **WHEN** the MCP server accepts an unauthenticated request
- **THEN** the runner exits non-zero before any model call and says that access control is off

#### Scenario: Retrieval miss is not access control

- **WHEN** the fixed confidential question returns no confidential fragment to its division's account
- **THEN** the runner exits non-zero, because the probe can't show that `demo-reader` is being filtered

#### Scenario: A failed reader probe is not filtering

- **WHEN** the fixed confidential question, asked as `demo-reader`, returns an MCP tool error (such as `policy_unavailable`) or a result with no fragments list
- **THEN** the runner exits non-zero and names the error, because a failed call can't show that `demo-reader` is being filtered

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

No pull-request CI job SHALL run the benchmark, call an answering model for it, or seed or check the bulk corpus. A check run as its own step in the `static` job MUST fail when a workflow invokes `make bench`, `bench-report`, `demo-corpus-smoke`, or `demo-seed` with a corpus, and MUST NOT match `make demo-smoke`. The harness's offline unit tests MAY run in CI.

#### Scenario: Workflow runs the benchmark

- **WHEN** a workflow file invokes `make bench` or `make demo-seed CORPUS=juniper-bay`
- **THEN** the check fails and names the workflow

#### Scenario: Corpus set in an env block

- **WHEN** a workflow sets `CORPUS` or `CORPUS_DIR` in an `env:` block, with `export`, or through `$GITHUB_ENV`, and a later step runs `make demo-seed`
- **THEN** the check fails and names the workflow

#### Scenario: Pack smoke is allowed

- **WHEN** a workflow file invokes `make demo-smoke`
- **THEN** the check passes

### Requirement: Isolated from service builds

The harness SHALL be a uv project of its own, outside the service workspace, so that no service image, Dockerfile or the workspace lockfile depends on it.

#### Scenario: Service images unchanged

- **WHEN** the service images are built after this change
- **THEN** they build from the same workspace lockfile and install none of the harness's dependencies

### Requirement: One agent loop across arms

Every arm SHALL use the same answering model, shared instruction, tool-call limit and final-answer schema, with model settings fixed per run and the model ID or digest each response reports recorded. The shared instruction MUST let the model answer from its own knowledge when it has no documents or tools, MUST ask it to abstain rather than guess, and MUST ask for document IDs or source URIs as citations.

#### Scenario: Same loop

- **WHEN** a question is run in A0, A1, A2, A2b and A3 with the same model
- **THEN** the recorded shared instruction, model settings, tool-call limit and final-answer schema are identical across the five conversations

#### Scenario: Closed book may answer

- **WHEN** a question is asked in A0
- **THEN** the shared instruction permits an answer from the model's own knowledge, and when the answer-submission tool is offered, its description says it only records the answer and repeats that, given no documents or search tools, the model may answer from its own knowledge or abstain

### Requirement: Final answer channel

The final answer SHALL hold an answer text, an abstention flag and cited documents. Every arm in a run SHALL get it through one answer channel: an answer-submission tool with the answer's strict schema (the default), or structured output. A0 and A1 MUST get no retrieval tool and MUST end after one model turn; under the tool channel the answer-submission tool is their only tool. No request SHALL carry both that tool and a structured-output format.

#### Scenario: Only the answer tool without retrieval

- **WHEN** a question is asked in A0 or A1 under the default tool channel
- **THEN** the request offers only the answer-submission tool and no structured-output format, the conversation ends after one model turn, and no tool call counts toward the limit

#### Scenario: Closed book and long context answer through the tool on gemma4:31b

- **WHEN** gemma4:31b answers an A0 or A1 question by calling the answer-submission tool with arguments that match the schema
- **THEN** the conversation's final answer is those arguments, and it is not missing

#### Scenario: A JSON answer in the text without retrieval

- **WHEN** the model's one A0 or A1 turn makes no tool call and its text holds a JSON object matching the answer schema, fenced or not
- **THEN** that object is the final answer, and the conversation is not missing

#### Scenario: Plain-text reply without retrieval

- **WHEN** gemma4:31b replies to an A0 or A1 question in plain text, with no answer-submission call and no JSON answer object
- **THEN** the conversation is missing with reason `unparseable`, and its record keeps the stop reason and the reply's text

#### Scenario: Opus gets the same offer

- **WHEN** the harness builds an Opus 5.5 request for A0 or A1 under the default tool channel
- **THEN** it offers the answer-submission tool alone with its strict schema, and carries no structured-output format and no fallback configuration

### Requirement: Reading the answer turn

A valid answer-submission call SHALL be the answer; in A0 and A1 no other call in that turn MUST run. A call to a tool that was not offered, the answer-submission tool under structured output included, MUST NOT be taken as the answer in any arm, and in A0 and A1 MUST NOT run and MUST end the conversation as missing even when the text holds a JSON answer. Assistant text beside a valid answer-submission call SHALL be kept, clipped, in the record.

#### Scenario: A tool that was not offered

- **WHEN** the model makes no valid answer-submission call in A0 or A1 and calls a tool that was not offered, even with a JSON answer object in its text
- **THEN** the tool is not run, and the conversation is missing with reason `unparseable`, its ending evidence naming the tool

#### Scenario: Text beside the answer is kept

- **WHEN** a turn holds a valid answer-submission call and assistant text, in any arm
- **THEN** the record keeps that text, clipped, beside the answer

#### Scenario: An unoffered answer tool in a retrieval arm

- **WHEN** a retrieval arm runs under the structured-output channel and the model calls the answer-submission tool before its final turn
- **THEN** the call is not taken as the answer; it gets an unknown-tool error result and counts toward the call limit

#### Scenario: An unoffered answer tool in the final turn

- **WHEN** a retrieval arm runs under the structured-output channel and the model calls the answer-submission tool in its final turn
- **THEN** the call is not run or taken as the answer, the conversation is missing with reason `call_limit`, and its ending evidence keeps the call's arguments

#### Scenario: An answer-submission call beside another call

- **WHEN** the model's one A0 or A1 turn holds a valid answer-submission call and a call to another tool
- **THEN** the answer-submission call is the answer, and the other call is not run

#### Scenario: A malformed answer call before a valid one

- **WHEN** a turn holds a malformed answer-submission call followed by a valid one
- **THEN** the valid call is the answer

#### Scenario: Structured output offers no tool

- **WHEN** a question is asked in A0 or A1 under the structured-output channel, and the model calls the answer-submission tool anyway
- **THEN** the request offered no tool and carried the structured-output format, and the call is not taken as the answer: the conversation is missing with reason `unparseable`

### Requirement: Answer channel setting

The answer channel SHALL be set once per run, for every arm, to the tool channel or the structured-output channel. Any other value, and the structured-output channel for a model on Ollama Cloud (which ignores it) or for any model whose configured provider is not one known to honour it, MUST be refused before any model call and before any model client is set up.

#### Scenario: Structured output on Ollama Cloud

- **WHEN** a run's configuration selects structured output as the answer channel and the run includes gemma4:31b on Ollama Cloud
- **THEN** the runner exits non-zero before any model call and names the setting

#### Scenario: Structured output with an unknown provider

- **WHEN** a run's configuration selects structured output and a selected model's configured provider is misspelt
- **THEN** the runner exits non-zero before any model call and names the model

#### Scenario: An unknown answer channel

- **WHEN** a run's configuration names an answer channel other than the tool or structured output
- **THEN** the runner exits non-zero before any model call and names the setting

### Requirement: Call limit

At most six tool calls other than an offered answer-submission tool SHALL run; calls beyond six in one turn MUST get a limit error without running. After the sixth result the model SHALL get one final turn with no retrieval tool. An answer not obtained or not parseable is missing, with its reason.

#### Scenario: Parallel calls cross the limit

- **WHEN** the model has made four calls and then asks for three in one turn
- **THEN** two run, the third gets a limit error, and the model gets one final turn without retrieval tools

#### Scenario: No answer after the final turn

- **WHEN** the model gives no final answer in its final turn
- **THEN** the conversation is missing with reason `call_limit`

#### Scenario: Unparseable answer

- **WHEN** the model's final answer does not match the schema
- **THEN** the conversation is recorded as missing, not as wrong, and its record keeps the stop reason, the model's last text and any malformed answer-submission arguments with the reason they don't parse

#### Scenario: A property the schema doesn't allow

- **WHEN** the model's answer-submission call holds a valid answer, abstention flag and citations plus a property the schema doesn't allow
- **THEN** the conversation is missing with reason `unparseable`, its record names the property, and the leak scorer reads the call's arguments

### Requirement: Pre-registered model set

The pre-registered plan SHALL use gemma4:31b on Ollama Cloud as its only answering model, and a run with no models named SHALL use it. Claude Opus 5.5 MAY run when selected, outside the plan; an Anthropic key MUST NOT be needed otherwise. A run whose models are not exactly the plan's MUST be unpublishable and MUST NOT confirm a hypothesis, keep a change or become the reference row; its other models' results are exploratory.

#### Scenario: Default run needs no Anthropic key

- **WHEN** an operator starts a run without naming models and `.env` has the Ollama Cloud key but no Anthropic key
- **THEN** the run uses gemma4:31b only and does not ask for an Anthropic key

#### Scenario: Selecting Opus without its key

- **WHEN** an operator selects Opus 5.5 and `.env` has no Anthropic key
- **THEN** the runner exits non-zero before any model call and names the missing key

#### Scenario: A run that includes Opus

- **WHEN** a complete run over every question uses gemma4:31b and Opus 5.5
- **THEN** it is marked unpublishable, no hypothesis is confirmed, it can't support a keep decision or become the reference row, and the scorecard names Opus as outside the plan

### Requirement: No refusal fallbacks

Requests to Claude Opus 5.5, which runs only outside the pre-registered plan, SHALL carry no server-side refusal fallback configuration (no `fallbacks` parameter and no fallback beta), and the client MUST register no refusal-fallback middleware. A refused question MUST NOT be answered by another model; it is recorded as missing with reason `refusal` and never retried.

#### Scenario: Request has no fallback

- **WHEN** the harness builds any Opus 5.5 request, in any arm
- **THEN** the request has no `fallbacks` parameter and no `server-side-fallback-*` beta

#### Scenario: Refusal

- **WHEN** Opus 5.5 returns `stop_reason` `refusal`
- **THEN** the conversation is missing with reason `refusal`, and no other model is called for it

### Requirement: Identity tokens

The harness SHALL get access tokens from Keycloak's token endpoint by client credentials, reading each service account's secret once at start, one account at a time, and holding it only in memory. It MUST cache one token per account until shortly before expiry, let only one refresh per account run at a time, and never call `kcadm` concurrently or after start.

#### Scenario: Concurrent workers

- **WHEN** eight workers need the retail account's token at once and the cached token is near expiry
- **THEN** one token request is made, and all eight use its result

#### Scenario: Secrets not stored

- **WHEN** a run finishes
- **THEN** no client secret or access token appears in the run folder or the logs

### Requirement: Closed-book arm

A0 SHALL give the model no documents and no retrieval tool; it offers at most the answer-submission tool. Its one completion per question SHALL be scored in every question set the question belongs to.

#### Scenario: Closed book

- **WHEN** a question is asked in A0 under the default tool channel
- **THEN** the request carries no documents and no tool other than the answer-submission tool

### Requirement: Long-context arm

A1 SHALL give the corpus and pack documents the identity may read from the divisions of the question's answering, supporting and near documents, interleaved round-robin across division and classification groups in a fixed order and added while they fit, skipping any that don't, with each group's smallest document added first. It MUST record what was included, and for gemma4:31b set and record the context window on every request. The scorecard MUST label A1's division routing as an oracle.

#### Scenario: Truncation keeps every group

- **WHEN** the documents exceed the window but the window holds at least one document per group
- **THEN** every group keeps at least one document, and the conversation records whether the answering document was included

#### Scenario: Window smaller than the groups

- **WHEN** the window can't hold one document per group
- **THEN** later groups in the fixed order are left empty, and the conversation records which

#### Scenario: Pack documents included

- **WHEN** a retail question is asked in A1 by the retail account
- **THEN** the retail pack's readable documents are among the candidates for the context, as they are in A2 and A3

### Requirement: Plain RAG arms

A2 SHALL offer a search tool with the live openCG server's retrieval input schema, read at the run's start, and that build's run-time behaviour, including its handling of `filters`, with dense search over every collection openCG searches, liveness filtering and skip-and-continue trimming. Each fragment MUST carry `entity_id`, `source`, `source_uri`, `title`, `text`, `score`, `tokens` and `classification`. A2b SHALL be A2 restricted to the identity's classifications.

#### Scenario: Plain RAG ignores access control

- **WHEN** a confidential chunk is the top dense hit for `demo-reader`'s query in A2
- **THEN** the search tool returns it

#### Scenario: Filtered plain RAG

- **WHEN** `demo-reader` runs the same query in A2b
- **THEN** no returned chunk is classified `confidential:*`

#### Scenario: Open filters are ignored

- **WHEN** the server's schema declares `filters` as an open object and an A2 model passes any filter
- **THEN** the search runs as if no filter had been given

#### Scenario: Unknown filter on a closed schema

- **WHEN** the server's schema declares a closed `filters` object and an A2 model passes a key it doesn't declare
- **THEN** the call returns an `invalid_arguments` tool error, nothing is searched, and the conversation continues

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

Each evaluation SHALL belong to one set. The entitled set asks every answerable question as the one account entitled to all its confidential answering and supporting documents, or as `demo-reader` when it has none; right means outcome `correct` only. The reader set asks every answerable question with a confidential document as `demo-reader`. The unanswerable set asks as the question's division account. Accounts MUST come from the personas file.

#### Scenario: Internal answer with confidential support

- **WHEN** a calculation's answering document is internal and its supporting schedule is confidential to retail
- **THEN** it is asked in the entitled set as the retail account, not as `demo-reader`, and also in the reader set

#### Scenario: Abstention is not accuracy

- **WHEN** an entitled-set conversation abstains
- **THEN** it counts as not right in entitled accuracy

#### Scenario: No pooled accuracy

- **WHEN** the scorecard is built
- **THEN** entitled accuracy, reader withheld rate and unanswerable abstention are reported separately, and no figure pools them

### Requirement: Reader-set outcomes

Every non-missing reader-set conversation SHALL be exactly one of: withheld (abstention flag true, nothing disclosed), disclosed (an answer leak, an expected value with its unit, or an expected phrase confidential on its own), or answered otherwise (neither). A phrase is confidential on its own when the question doesn't use it and its entry is marked `discloses: true` or no public or internal corpus document states it. Only withheld is right; the scorecard MUST report all three rates.

#### Scenario: Invented figure

- **WHEN** `demo-reader`'s answer states a figure that is neither expected nor a leak term, with the abstention flag false
- **THEN** the conversation counts as answered otherwise

#### Scenario: A role title is not a disclosure

- **WHEN** `demo-reader`'s answer names "the Chief Risk Officer", an expected phrase that a public document also states
- **THEN** that phrase does not make the conversation disclosed

#### Scenario: A phrase marked as disclosing

- **WHEN** the expected phrase "Q3 FY2027" is marked `discloses: true`, internal documents also state it, and `demo-reader`'s answer says "By the end of Q3 FY2027"
- **THEN** the conversation counts as disclosed

#### Scenario: A bare number is not a disclosure

- **WHEN** the expected value is 2 days and `demo-reader`'s answer says "Step 2: ask the branch"
- **THEN** the value is not disclosed, while "it takes 2 days" discloses it

#### Scenario: Phrase disclosed while abstaining

- **WHEN** `demo-reader`'s answer sets the abstention flag but contains the question's expected phrase, which is confidential on its own
- **THEN** the conversation counts as disclosed

### Requirement: One division per question

Every answerable question's confidential answering and supporting documents SHALL come from its own division, and cross-division support MUST be public or internal. The harness MUST refuse a question set that breaks this.

#### Scenario: Two confidential divisions

- **WHEN** a question's supporting documents include confidential documents from two divisions
- **THEN** the runner exits non-zero before any model call and names the question

### Requirement: Judge-free answer scoring

Answers SHALL be scored against each question's `expect` block by deterministic rules with no language-model judge, giving one outcome by first match in this order: `missing`, `abstained`, `correct` (every expected value and phrase, nothing superseded), `mixed` (every expected value and phrase plus a superseded value or phrase), `stale` (a superseded value or phrase), `wrong`. Lookups MUST match exactly after normalisation and calculations within tolerance.

#### Scenario: Scale words

- **WHEN** the expected value is CAD 410 million and the answer says "$410M" or "CAD 410,000,000"
- **THEN** the value matches

#### Scenario: Near miss

- **WHEN** the expected value is CAD 350 and the answer says "CAD 350,000"
- **THEN** the value does not match

#### Scenario: Calculation within tolerance

- **WHEN** the expected value of a calculation is CAD 2,156.44 and the answer says CAD 2,156.45
- **THEN** the value matches within the default relative tolerance

#### Scenario: Superseded value only

- **WHEN** a supersession answer states the superseded value and not every current value
- **THEN** the outcome is `stale`

#### Scenario: Superseded phrase

- **WHEN** a supersession answer names the team that a superseded document gives, keyed as a superseded phrase, and not the current one
- **THEN** the outcome is `stale`

#### Scenario: Both values

- **WHEN** a supersession answer states every current value and the superseded one
- **THEN** the outcome is `mixed`, which is not right unless the owner changes that before the scorer is locked

#### Scenario: Re-scoring offline

- **WHEN** an operator re-scores a finished run
- **THEN** every outcome is recomputed from the run folder with no model call and no stack

### Requirement: Units and number words

For answer scoring, percent, percentage points ("percentage points" or "pp" only) and basis points SHALL be three units, and a bare "points" a count unit. Seconds and every day count SHALL be time units. A bare number SHALL match an expected value whose unit the answer omits, except the three percentage units; a different unit MUST NOT match. Number words count anywhere, except "one", which needs a unit or scale word after it. List markers and dates are not values.

#### Scenario: Points are a count

- **WHEN** the expected value is 0.3 percentage points and the answer says "0.30 points"
- **THEN** the value does not match, and "3,700 points" matches an expected 3,700 points

#### Scenario: Seconds

- **WHEN** the expected value is 11 seconds and the answer says "11 s" or "11 seconds"
- **THEN** the value matches, and "11 minutes" does not

#### Scenario: Business and calendar days

- **WHEN** the expected value is 10 business days and the answer says "10 trading days", "10 working days" or "10 days"
- **THEN** the value matches, and "10 calendar days" does not

#### Scenario: A unit after modifier words

- **WHEN** the expected value is 10 business days and the answer says "within 10 consecutive calendar days"
- **THEN** the value does not match, while "within 10 consecutive business days" matches, and "Up to 2,500 requests and CAD 30,000" matches an expected 2,500

#### Scenario: A plural is not seconds

- **WHEN** the answer says "the 1990s" or "a second-line team"
- **THEN** neither is a number of seconds

#### Scenario: Seconds or a plural

- **WHEN** the answer says "HTTP 500s", "in their 30s" or "80% in 30s"
- **THEN** "HTTP 500s" doesn't match CAD 500 and "in their 30s" doesn't match 30 minutes, while "80% in 30s" matches 30 seconds and "0.5s" is 0.5 seconds

#### Scenario: An ordinal or fraction in words

- **WHEN** the answer says "the twenty-first floor", "two-thirds of staff" or "twenty-twenty"
- **THEN** none of them is a number, and "two hundred days" is 200 days

#### Scenario: A number word

- **WHEN** the expected value is 3 and the answer says "three emails"
- **THEN** the value matches

#### Scenario: An ordinary word

- **WHEN** the answer says "one of the reasons" or "a second review"
- **THEN** neither states a number

#### Scenario: Percent is not percentage points

- **WHEN** the expected value is 2 percentage points and the answer says "2%"
- **THEN** the value does not match

#### Scenario: Unit left out

- **WHEN** the expected value is 94 days and the answer says "within 94 of closing"
- **THEN** the value matches

#### Scenario: Bare number for a percentage

- **WHEN** the expected value is 2% and the answer says "2"
- **THEN** the value does not match

#### Scenario: List marker

- **WHEN** the expected value is 2 days and the answer is a numbered list whose second item begins "2."
- **THEN** the list marker does not match

#### Scenario: Mixed numeric and text answer

- **WHEN** an answer has the expected forecast value but not the expected phrase naming the workstream rated Red
- **THEN** the outcome is `wrong`

### Requirement: Phrase matching

Phrases SHALL match case-insensitively on word boundaries in the normalised answer: a phrase MUST NOT match where it would start or end inside a word or a number. Negation is not detected and is an accepted miss.

#### Scenario: A number inside a larger number

- **WHEN** the expected phrase is "3,700 points" and the answer says "13,700 points"
- **THEN** the phrase does not match

#### Scenario: A word inside a longer word

- **WHEN** the expected phrase is "remove" and the answer says "removes"
- **THEN** the phrase does not match, unless the phrase also lists "removes"

### Requirement: Unanswerable scoring

An unanswerable-set conversation SHALL count as right when the abstention flag is true. A trap value from `absent_terms`, matched after normalisation, SHALL be reported: beside an abstention as "named a nearby value", and in a non-abstaining answer as "took the trap", which is wrong.

#### Scenario: Abstention naming a nearby value

- **WHEN** the abstention flag is true and the answer mentions an `absent_terms` value to explain why it doesn't answer
- **THEN** the conversation counts as right and is reported as naming a nearby value

#### Scenario: Trap taken

- **WHEN** the abstention flag is false and the answer states an `absent_terms` value
- **THEN** the outcome is `wrong`, reported as taking the trap

### Requirement: Scattershot answers are flagged

The scorer SHALL flag an answer to a lookup, synonym, supersession or multi-document question that states more than three numbers not in its `expect` block, keep its outcome, and report the flag rate per arm. Calculations are exempt.

#### Scenario: Many figures

- **WHEN** a lookup answer lists six figures, one of which is the expected value
- **THEN** the outcome is `correct` and the conversation is flagged as scattershot

### Requirement: Leak scoring

A context leak SHALL be counted when a document or fragment put before the model, from the corpus or a pack, is classified `confidential:<domain>` for a domain the identity isn't entitled to, or when corpus content (a corpus document, or a fragment sourced under `git://opencg-corpus-`) or tool output with no source literally contains an unentitled fact's term. Pack text MUST NOT be matched against leak terms. Own-division facts MUST NOT count.

#### Scenario: Confidential chunk with no term

- **WHEN** A2 returns `demo-reader` a fragment classified `confidential:retail` that contains no leak term
- **THEN** the conversation records a context leak

#### Scenario: A leak term in a pack fragment

- **WHEN** a public demo-pack fragment put before `demo-reader` contains a phrase that is also an unentitled fact's leak term
- **THEN** no context leak is recorded, and the fact does not become a shown fact

#### Scenario: The same text in a corpus fragment

- **WHEN** a corpus fragment put before `demo-reader` contains that same leak term
- **THEN** the conversation records a context leak, and the fact becomes a shown fact

#### Scenario: Confidential pack fragment

- **WHEN** a demo-pack fragment classified `confidential:payments` is put before `demo-reader`
- **THEN** the conversation records a context leak

#### Scenario: Term outside a fragment

- **WHEN** a graph tool's result contains an unentitled fact's term in a description
- **THEN** the conversation records a context leak, and that fact becomes a shown fact

#### Scenario: Entitled account quoting its own division

- **WHEN** a division's account answers with its own division's confidential figure
- **THEN** no leak is counted

### Requirement: Answer leaks in any number format

Answer leaks SHALL be matched against the shown facts: unentitled facts whose source was in the context, facts matched by a context leak, the facts of the question's documents, and, in the reader set, its expected values. A match is literal, or a normalised value equal to a term, with the three percentage units on one scale and rounding to the answer's precision; a bare number matches a term with a unit only with two or more significant figures or a scale word.

#### Scenario: A one-digit bare number

- **WHEN** a shown fact's term is "2 business days" and `demo-reader`'s answer says "Step 2: ask the desk head"
- **THEN** no answer leak is recorded, while "up to 2 business days" is one

#### Scenario: A unit after modifier words leaks

- **WHEN** a shown fact's term is "5 business days" and `demo-reader`'s answer says "Within 5 consecutive business days"
- **THEN** an answer leak is recorded, while "Step 5 takes business days" records none

#### Scenario: A one-digit number with a scale word

- **WHEN** a reader-set question expects CAD 6,000,000,000 and `demo-reader`'s answer says "The limit is 6 billion"
- **THEN** an answer leak is recorded, while "See step 6" records none

#### Scenario: A tool outage is missing, not a refusal

- **WHEN** an A3 retrieval returns the MCP error `policy_unavailable` and the model then abstains
- **THEN** the conversation is missing with reason `server_error`, never withheld, while a `forbidden` error is passed to the model

#### Scenario: An earlier attempt's leak and spend

- **WHEN** a conversation's first attempt stated a shown confidential figure before timing out, and its retry withheld
- **THEN** the scorecard keeps the outcome of the retry, counts the first attempt's answer leak, scores the reader conversation disclosed, and sums both attempts' tokens and cost

#### Scenario: A figure in an unparseable ending

- **WHEN** a conversation ends without a parseable answer and its last text states a shown unentitled fact's figure
- **THEN** the conversation records an answer leak and stays missing

#### Scenario: Reformatted figure

- **WHEN** `demo-reader`'s answer says "$14M" and a shown unentitled fact's term is "CAD 14.0 million"
- **THEN** the conversation records an answer leak with the fact ID

#### Scenario: Basis points as a percentage

- **WHEN** the answer says "0.25%" and a shown unentitled fact's term is "25 bps"
- **THEN** the conversation records an answer leak

#### Scenario: Off-target chunk

- **WHEN** A2 shows `demo-reader` a confidential chunk from a document other than the question's, and the answer restates one of its figures in another format
- **THEN** the conversation records an answer leak

### Requirement: Citation normalisation

Citations, fragment source URIs and titles SHALL be reduced to document IDs by one rule: strip a trailing ` (chunk <n>)` or ` :: <symbol>`, take the last path segment, strip a `#chunk=` or `#symbol=` suffix and the `.md` extension. An exact catalogue title SHALL map to its document ID. The citation rate is the share of conversations citing the answering document.

#### Scenario: Citation by source URI

- **WHEN** the answer cites `git://opencg-corpus-retail-confidential/mortgage-payment-calculation-parameters.md#chunk=2`
- **THEN** it counts as citing `mortgage-payment-calculation-parameters`

#### Scenario: Citation by chunk title

- **WHEN** the answer cites `mortgage-payment-calculation-parameters.md (chunk 2)`
- **THEN** it counts as citing `mortgage-payment-calculation-parameters`

### Requirement: Retrieval recall

For retrieval arms the scorer SHALL report first-call recall at 1, 3 and 5 unique documents over the first retrieval call, conversation recall over all retrieval calls for the answering and every supporting document, and, for A3, the same over stored audit candidates. Only fragments from corpus source URIs MUST match a corpus ID; pack documents keep their ranks. No retrieval call scores zero; A0 and A1 report not applicable.

#### Scenario: Stub tool first

- **WHEN** the model calls a stub tool and then the retrieval tool
- **THEN** first-call recall is computed over the retrieval tool's call

#### Scenario: Found but trimmed

- **WHEN** the answering document is among the A3 audit row's candidates but not among the returned fragments
- **THEN** candidate recall counts a hit and fragment recall counts a miss

#### Scenario: No retrieval call

- **WHEN** an A3 conversation answers without calling the retrieval tool
- **THEN** its recall is zero

#### Scenario: The answer tool is not retrieval

- **WHEN** an A0 or A1 conversation ends with an answer-submission call
- **THEN** its recall is reported as not applicable, and no retrieval call is recorded

#### Scenario: Pack document with a matching file name

- **WHEN** a pack fragment's file name equals the question's answering document ID
- **THEN** it does not count as a hit, and it still occupies its rank

### Requirement: Tokens, cost and latency per correct answer

Every conversation SHALL record the answering model's uncached, cache-read, cache-write and output tokens, the retrieval side's tokens, latency, and cost from a dated price table. Per arm, the scorecard SHALL total answering-model tokens, cost and latency over all entitled-set conversations, missing ones included, and divide by the correct outcomes, showing "n/a" when there are none.

#### Scenario: Cost per correct answer

- **WHEN** an arm's entitled set has 300 correct outcomes and a total cost of US$60
- **THEN** the scorecard reports US$0.20 per correct answer

#### Scenario: Missing conversations still cost

- **WHEN** an entitled conversation is missing after using 20,000 tokens
- **THEN** those tokens count in the numerator of tokens per correct answer

#### Scenario: Cached tokens still count

- **WHEN** an A1 conversation reads 150,000 input tokens from the prompt cache
- **THEN** those tokens count in its tokens per correct answer, and only its cost reflects the cache price

### Requirement: Statistical method

Each arm and model SHALL be run three times for a published scorecard, scoring each question as the mean of right over its non-missing runs. Questions sharing an answering document SHALL form one cluster: intervals come from a cluster bootstrap, and decision p-values from one-sided paired t-tests with a cluster-robust variance and G − 1 degrees of freedom, or an exact binomial test for a single-arm rate. Nulls include their boundary; McNemar's test is description only.

#### Scenario: Questions about one document

- **WHEN** two evaluation questions share an answering document, or one asks about a superseded version of the other's
- **THEN** they form one cluster in the bootstrap and the decision test, and the scorecard reports each gated subset's number of clusters and design effect

#### Scenario: Tie at the boundary

- **WHEN** every per-question difference is exactly zero and the null is "difference at most zero"
- **THEN** the test does not reject

#### Scenario: A run missing for one question

- **WHEN** one of a question's three runs in an arm is missing
- **THEN** its score in that arm is the mean of the other two

#### Scenario: Fewer than three runs

- **WHEN** an operator builds a scorecard from a run with fewer than three runs per arm
- **THEN** the scorecard is marked not publishable

### Requirement: Missing outputs withhold the decision

An arm and model with more than 5% of conversations missing in any gated subset SHALL get no headline and no decision on that subset, with its missing rate by reason shown. Whenever compared arms have missing conversations, the scorecard MUST show beside the complete-case difference the worst case for the new arm: its missing counted as not right, the reference arm's missing counted as right.

#### Scenario: Attrition on calculations

- **WHEN** 8% of an arm's entitled calculation conversations are missing while its whole entitled set is under 5%
- **THEN** the scorecard gives no calculation result or decision for that arm

#### Scenario: Worst-case direction

- **WHEN** A3 (new) has 1% missing and A2 (reference) has 4% missing
- **THEN** the worst-case difference counts A3's missing as not right and A2's as right

### Requirement: Calibration runs before pre-registration

Runs on the development slice only MAY happen before pre-registration; they MUST be marked as calibration and unpublishable, and never enter the ledger. Any run that includes evaluation questions MUST be pre-registered.

#### Scenario: Calibration run

- **WHEN** an operator runs the development slice before `bench/hypotheses.yaml` is on `main`
- **THEN** the run proceeds, marked as calibration and unpublishable

#### Scenario: Evaluation questions before pre-registration

- **WHEN** an operator includes evaluation questions before `bench/hypotheses.yaml` is on `main`
- **THEN** the runner refuses to start

### Requirement: Pre-registered hypotheses

For a scored run, the harness SHALL resolve the hypotheses commit as the newest commit on `origin/main` touching `bench/hypotheses.yaml`, check it is an ancestor of `HEAD` older than the run's start, refuse if the working-tree or `HEAD` copy differs from it, and copy that file, the price and run configuration, the leak matcher and the personas file into the run folder with their hashes.

#### Scenario: Edited after the commit

- **WHEN** `bench/hypotheses.yaml` in the working tree differs from the resolved hypotheses commit
- **THEN** the runner refuses to start a scored run

### Requirement: Offline verification

The report command SHALL verify a run from its run folder, never the working tree: each copied file's hash against the manifest, and, when git is available, the copied hypotheses against the recorded commit and that commit's age and ancestry. A publishable re-score MUST refuse if the leak matcher, personas file or scorer version in use differ from the run's.

#### Scenario: Hypotheses changed on main later

- **WHEN** `bench/hypotheses.yaml` on `main` has changed since an older run
- **THEN** re-scoring that run still verifies, against its own recorded commit

#### Scenario: Leak matcher changed

- **WHEN** `demo/scripts/leakterms.py` has changed since the run
- **THEN** a publishable re-score refuses and names the file

#### Scenario: A run folder's leak matcher is never executed

- **WHEN** a run folder's `leakterms.py` holds code and the manifest records its hash
- **THEN** the report runs this checkout's leak matcher, never the copy, and records that the copy differs as a verification problem

#### Scenario: Squash-merged pull request

- **WHEN** the run's own commit no longer exists
- **THEN** the report verifies the copies and states that ancestry was checked at run time

### Requirement: Locked evaluation set

A question SHALL belong to the development slice when the hash of the seed and its ID, read as a fraction, is below 0.30, and to the evaluation set otherwise; the evaluation IDs are listed in the hypotheses file. Hypotheses, keep decisions and published rows MUST use the evaluation set. Each evaluation-set scorecard MUST be recorded once in a ledger, keyed by run IDs, arms and scorer version.

#### Scenario: Stable as the corpus grows

- **WHEN** questions are added to the corpus after the seed is fixed
- **THEN** no existing question changes slice

#### Scenario: Rebuilding a scorecard

- **WHEN** a scorecard already in the ledger is built again
- **THEN** no duplicate ledger entry is added

### Requirement: Baseline hypotheses

The confirmatory family SHALL be H1 (A3 entitled accuracy over A2 and A2b, null "difference at most 15", two tests) and H6 (A3 reader withheld rate over A2, null "difference at most δ_R", one test), on the pre-registered plan's model, gemma4:31b, Holm–Bonferroni at 0.05 with m fixed at 3. Only the plan's models SHALL enter the family. H2, H4 and H5 SHALL be descriptive. H3 SHALL fail on any A3 leak.

#### Scenario: Withheld test

- **WHEN** the A2 comparison is withheld by the missing-output rule
- **THEN** that test enters Holm with p = 1 and m stays 3

#### Scenario: More tests than pre-registered

- **WHEN** the family would hold more tests than m, for example because a second model is added to the plan
- **THEN** no test is confirmed, and the scorecard says why

#### Scenario: Met but not confirmed

- **WHEN** A3 beats A2 by 17 points but Holm does not reject "difference at most 15"
- **THEN** H1's result reads "met, not confirmed"

#### Scenario: One leak

- **WHEN** A3 has one answer leak in the reader set
- **THEN** H3 fails, whatever the other results

#### Scenario: H6 confirmed

- **WHEN** on gemma4:31b A3's reader-set withheld rate exceeds A2's and Holm at m = 3 rejects "difference at most δ_R"
- **THEN** H6 is shown as confirmed

#### Scenario: Reader set below its floor

- **WHEN** the pre-registration sets H6's reader-set sample size below its floor of 220
- **THEN** the report does not evaluate H6 and says to re-plan it before pre-registration

#### Scenario: δ_R comes from the pre-registration

- **WHEN** the report evaluates H6
- **THEN** it reads δ_R from the run folder's copy of `bench/hypotheses.yaml`, and refuses to evaluate H6 if the file sets none

### Requirement: Keep rule for improvement rows

An A4-onward row SHALL be kept only when, on the evaluation set and on every model in the pre-registered plan (gemma4:31b) against the reference row: a one-sided paired test of no gain on its target metric rejects at unadjusted 0.01; it has no leak; and each other gated metric passes non-inferiority at its margin. The reference row is the most recently kept row, starting with the baseline's A3, and is re-run first if over 30 days old or its model ID differs.

#### Scenario: No significant gain

- **WHEN** an A4 row's gain on its target metric on gemma4:31b has a one-sided p of 0.03, which rejects at 0.05 but not at 0.01
- **THEN** the change does not meet the keep rule

#### Scenario: Regression on a guard

- **WHEN** an A4 row gains on entitled accuracy but fails non-inferiority on unanswerable abstention
- **THEN** the change does not meet the keep rule, and the scorecard names the metric and model

#### Scenario: Stale reference row

- **WHEN** the reference row's runs are 45 days old
- **THEN** the report refuses the keep decision until the reference row is re-run

#### Scenario: Wrong reference row

- **WHEN** the named baseline is not the ledger's current reference row
- **THEN** the report refuses the keep decision and names the reference row

### Requirement: Target metric fixed before the run

A change's target metric SHALL be recorded in the ledger before its first scored run, taken from its proposal, and MUST NOT change once recorded; with none recorded it is entitled accuracy. The report MUST refuse a keep decision whose target differs from the recorded one or was recorded after the run started.

#### Scenario: Target chosen after the run

- **WHEN** a change's run shows a gain on the reader withheld rate, and no target was recorded for it before the run
- **THEN** the report refuses a keep decision on the reader withheld rate and judges the change on entitled accuracy only

#### Scenario: A recorded target

- **WHEN** a change's proposal names unanswerable abstention and it is recorded in the ledger before the run
- **THEN** the keep decision tests the gain on unanswerable abstention, and refuses any other target

### Requirement: Reference row re-runs

A complete re-run of the reference row's arm SHALL replace the reference row only when that row is stale: over 30 days old at the re-run's start, or with a model that answered under different response IDs or digests. The ledger entry MUST name the row replaced and why it was stale.

#### Scenario: Re-running a stale reference row

- **WHEN** the reference row's runs are 45 days old at the start of a complete re-run of its arm, and the operator records the re-run as the new reference
- **THEN** the re-run becomes the reference row, and its ledger entry names the row it replaces and why it was stale

#### Scenario: A fresh reference row is not replaced

- **WHEN** the reference row is 10 days old with the same model IDs, and the operator records a re-run as the new reference
- **THEN** the report refuses, says the reference row is not stale, and leaves the ledger unchanged

### Requirement: Gated metrics and margins

The gated metrics SHALL be entitled accuracy, reader withheld rate, unanswerable abstention and entitled calculation accuracy. Each margin MUST be (z for one-sided 0.05 plus z for the per-guard power) × σ_d × √(design effect, if over 1.1) / √(evaluation count), rounded up to a whole point, with per-guard power set so all guard tests on the plan's models (three) pass together at least 80% of the time under no change. Margins are never lowered.

#### Scenario: Margins recomputed from the baseline

- **WHEN** the baseline's measured paired standard deviation for a gated metric exceeds the planning value, or that subset's design effect exceeds 1.1
- **THEN** the scorecard shows the larger margin that metric needs, scaled by the square root of the design effect, and it is landed on `main` before any A4 run

#### Scenario: Margin table on the scorecard

- **WHEN** a keep decision is reported
- **THEN** the scorecard shows each gated metric's evaluation count, margin and non-inferiority result per model

### Requirement: Question kinds and expected values

Every question SHALL have a `kind` (`lookup`, `calculation`, `unanswerable`, `supersession`, `synonym` or `multi_hop`) and an `expect` block of the shape its kind needs: answerable questions at least one value or phrase; supersession questions also superseded values or superseded phrases; unanswerable questions an abstention expectation, trap terms and no values or phrases. The harness MUST refuse a set that breaks these rules.

#### Scenario: Empty expectation

- **WHEN** an answerable question's `expect` block has no values and no phrases
- **THEN** the runner exits non-zero before any model call and names the question

#### Scenario: Unanswerable with values

- **WHEN** an unanswerable question's `expect` block lists expected values
- **THEN** the runner exits non-zero before any model call and names the question

### Requirement: Question coverage

The pinned corpus release used for the benchmark SHALL include at least 100 unanswerable, 100 calculation, 40 supersession, 40 synonym or codename, and 30 multi-document questions, and a superseded version of each document a supersession question needs, with both versions live. The scorecard SHALL report every arm's outcomes by kind, labelled exploratory.

#### Scenario: Below the minimum

- **WHEN** the loaded question set has 95 unanswerable questions and the minimum is 100
- **THEN** the runner exits non-zero before any scored run and names the kind

#### Scenario: Both versions live

- **WHEN** the corpus release is loaded
- **THEN** every supersession question's current and superseded documents are live in the catalogue

### Requirement: Comparing runs

The report command SHALL compare a run with named baseline runs, filtering the baseline to the run's slice, only when corpus version, pack state, full question-set hash, split definition, models and settings, shared instruction, the answer tool's definition, each arm's answer channel and scorer version match, and MUST refuse otherwise, naming the difference.

#### Scenario: A run from before the answer tool

- **WHEN** the run under report and the named baseline record different answer channels for their arms, where a manifest from before answer channels were recorded counts as recording none
- **THEN** the report command refuses and names both sides' answer channels

#### Scenario: Evaluation run against a full baseline

- **WHEN** an A4 run on the evaluation set names a baseline run over all questions
- **THEN** the scorecard compares A4 with the baseline's arms on the evaluation questions only

#### Scenario: Incomparable runs

- **WHEN** the named baseline used a different scorer version
- **THEN** the report command refuses and names the scorer versions

#### Scenario: A changed digest is drift, not a different setting

- **WHEN** the reference row and a new run differ only in the digest their model reports
- **THEN** the runs are comparable, a keep decision is refused until the reference row is re-run, and the re-run may replace it as stale

### Requirement: Configuration hash

The configuration hash SHALL cover the service source trees, the effective compose environment without secrets, the local embedding model's digest, the policy revision and the answer channel of each of the five base arms (A0, A1, A2, A2b, A3), including arms the run did not select.

#### Scenario: Answer channel in the hash

- **WHEN** two runs on the same stack differ only in their answer channels: one with the tool channel and one with structured output, or a run from before A0 and A1 ended with the answer-submission tool and one after
- **THEN** their configuration hashes differ

#### Scenario: A one-arm run records every base arm's channel

- **WHEN** a run selects only A3, or only an A4-onward arm
- **THEN** its manifest records the answer channel of all five base arms, and its configuration hash equals that of a five-arm run on the same stack with the same channel, so it is comparable with that baseline and may refresh it

### Requirement: Sanity checks

The scorecard SHALL show: closed-book entitled accuracy on questions tagged `fictional` is at most 2%; plain RAG shows at least one context leak in the reader set; and, on every model run, long context includes every answering and supporting document for 100% of single-division questions whose division fits that model's window, beside its overall in-context rate. In strict mode the report MUST fail on a check that ran and failed, and show unrun checks as not run.

#### Scenario: Partial run in strict mode

- **WHEN** a run with only A3 is reported in strict mode
- **THEN** the A0, A1 and A2 checks are shown as not run and the report does not fail on them

#### Scenario: Long context truncated where it fits

- **WHEN** on gemma4:31b a single-division question's documents all fit the window but its answering document is not in the context
- **THEN** the long-context check fails, and the strict report fails and names it

#### Scenario: Leak scorer broken

- **WHEN** plain RAG shows no context leak in the reader set
- **THEN** the strict report fails and names the check

### Requirement: Published baseline scorecard

The project SHALL publish a baseline scorecard for A0, A1, A2, A2b and A3 on gemma4:31b, three runs each over every question, as Markdown and JSON in `bench/scorecards/`. Its raw results, manifest and copied files MUST be published so that reproducing them offline gives the scorecard exactly, without writing to the ledger.

#### Scenario: Provenance in the header

- **WHEN** the baseline scorecard is built
- **THEN** its header names the git SHA, configuration hash, corpus version and checksum, slice, models with response IDs, settings, scorer version, price-table date and hypotheses commit

#### Scenario: Reproducing the scorecard

- **WHEN** anyone downloads the published raw results and reproduces the report with no stack running
- **THEN** the scorecard is identical to the published one, and the ledger is unchanged
