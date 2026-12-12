## MODIFIED Requirements

### Requirement: Entitlement enforcement at assembly

The retrieval path SHALL run an entitle stage (span `pipeline.entitle`) between hybrid retrieval and assemble. It MUST send all candidates to the `opencg.entitlement` policy in one request, remove every denied candidate, and only then apply the token budget, so denied candidates never consume budget. The span MUST record `candidates_in`, `denied`, `policy_revision` and `latency_ms`. The assemble stage MUST NOT contain role or classification rules of its own.

When `retrieval.basics.entitle_backfill` is on (the default), hybrid retrieval MUST return up to `min(top_k × retrieval.entitle_overfetch, 200)` fused candidates, and the entitle stage MUST keep the first `top_k` allowed candidates in fused order. Allowed candidates beyond `top_k` MUST be recorded in the audit row's decisions with `decision = "drop"` and `reason = "beyond_top_k"`. The span MUST also record `requested`, `allowed` and `short`, where `short` is `top_k` minus the number kept, floored at zero.

`/retrieve` MUST reject a `top_k` outside 1 to 200 with HTTP 422, and the MCP tool MUST reject it as invalid arguments before calling the pipeline. Hybrid retrieval MUST NOT return more than 200 candidates, whether `retrieval.basics.entitle_backfill` is on or off.

When `retrieval.rerank.enabled` is on, the rerank pool `min(max(top_k, retrieval.rerank.candidates), 200)` SHALL take the place of `top_k` above in sizing hybrid retrieval's candidates, with backfill on or off, and in the number of allowed candidates the entitle stage keeps; with backfill off the entitle stage keeps every allowed candidate, as before. The entitle stage MUST record as `beyond_top_k` only allowed candidates beyond the pool; the rerank stage decides the rest. `short` MUST still be `top_k` minus the allowed candidates kept, floored at zero. The rerank stage then keeps `top_k`.

#### Scenario: Principal lacks entitlement

- **WHEN** a retrieved document is classified `confidential:legal` and the principal does not have the `legal` role
- **THEN** the document is excluded from the response
- **AND** the audit record contains the document ID, the policy package consulted, the policy revision and the `deny` decision

#### Scenario: Denied candidates do not use the budget

- **WHEN** the top-scored candidate is denied and the remaining candidates fit the budget only without it
- **THEN** the response includes the remaining allowed candidates up to the budget

#### Scenario: One policy call per request

- **WHEN** a `/retrieve` call produces 40 candidates
- **THEN** the pipeline sends exactly one request to the OPA entitlement endpoint

#### Scenario: Denied candidates are backfilled

- **WHEN** rerank is off, a principal without the `payments` role retrieves with `top_k = 10`, the ten best fused candidates include four classified `confidential:payments`, and at least ten allowed candidates exist among the overfetched candidates
- **THEN** the entitle stage keeps ten allowed candidates
- **AND** exactly one OPA request is sent
- **AND** the span records `short = 0`

#### Scenario: Not enough allowed candidates

- **WHEN** rerank is off, only six allowed candidates exist among the overfetched candidates and `top_k = 10`
- **THEN** the entitle stage keeps six candidates
- **AND** the span records `short = 4`

#### Scenario: Allowed overflow is audited

- **WHEN** rerank is off and more than `top_k` overfetched candidates are allowed
- **THEN** each allowed candidate beyond `top_k` appears in the audit row's `candidate_decisions` with `decision = "drop"` and `reason = "beyond_top_k"`

#### Scenario: top_k outside the range is rejected

- **WHEN** a `/retrieve` call asks for `top_k = 250` or `top_k = 0`
- **THEN** the pipeline responds with HTTP 422
- **AND** no OPA request is sent

#### Scenario: The candidate cap holds with backfill off

- **WHEN** a `/retrieve` call asks for `top_k = 200` with backfill off
- **THEN** hybrid retrieval returns at most 200 candidates
- **AND** the one OPA request decides at most 200 candidates

#### Scenario: The rerank pool sizes retrieval and entitlement

- **WHEN** rerank is on with `retrieval.rerank.candidates = 20`, `top_k = 5`, backfill on with `entitle_overfetch = 3`, and at least 20 candidates are allowed
- **THEN** hybrid retrieval returns up to 60 candidates and the one OPA request decides them
- **AND** the entitle stage keeps 20 allowed candidates and records `short = 0`
- **AND** the reranker receives those 20

#### Scenario: Allowed overflow past the rerank pool

- **WHEN** rerank is on with `retrieval.rerank.candidates = 20`, `top_k = 5`, 25 overfetched candidates are allowed, and the rerank call succeeds
- **THEN** the five allowed candidates beyond the first 20 appear in `candidate_decisions` with `reason = "beyond_top_k"`
- **AND** the 15 of the first 20 that rerank cuts appear with `reason = "rerank_cut"`

#### Scenario: The rerank pool with backfill off

- **WHEN** rerank is on with `retrieval.rerank.candidates = 20`, `top_k = 5` and backfill off
- **THEN** hybrid retrieval returns up to 20 candidates
- **AND** the entitle stage keeps every allowed one of them

#### Scenario: Short is measured against top_k with rerank on

- **WHEN** rerank is on with `retrieval.rerank.candidates = 20`, `top_k = 10`, and only six allowed candidates exist among the overfetched candidates
- **THEN** the entitle stage keeps six candidates
- **AND** the span records `short = 4`

## ADDED Requirements

### Requirement: Rerank and compression switches

The pipeline SHALL read two switches, `retrieval.rerank.enabled` and `retrieval.compression.enabled`, both defaulting to `false` and overridable through `OPENCG__RETRIEVAL__RERANK__ENABLED` and `OPENCG__RETRIEVAL__COMPRESSION__ENABLED`. With both off, `/retrieve` MUST behave exactly as it does without this change: the same candidates reach OPA, and the same fragments are returned in the same order.

#### Scenario: Both switches off by default

- **WHEN** the pipeline starts with the shipped `opencg.yaml` and no rerank or compression variables set
- **THEN** `/retrieve` emits no `pipeline.rerank` or `pipeline.compress` span
- **AND** `usage.by_stage` has no `rerank` or `compress` entry
- **AND** no request is sent to the rerank endpoint

### Requirement: Switches in the compose configuration

The compose `pipeline` service SHALL name both switches in its `environment:` block as keys with no value, so each is passed through only when set in the shell or `.env`, and `opencg.yaml` governs when it is unset. A Compose default MUST NOT be given, because any value set there overrides `opencg.yaml`.

#### Scenario: Switches in the rendered compose configuration

- **WHEN** `.env` sets `OPENCG__RETRIEVAL__RERANK__ENABLED=true` and the compose configuration is rendered with `--env-file .env`
- **THEN** the `pipeline` service's environment shows `OPENCG__RETRIEVAL__RERANK__ENABLED: "true"`

#### Scenario: Unset switches leave opencg.yaml in charge

- **WHEN** neither switch is set in the shell or `.env`
- **THEN** the pipeline container's environment has no `OPENCG__RETRIEVAL__RERANK__ENABLED` or `OPENCG__RETRIEVAL__COMPRESSION__ENABLED`
- **AND** the switches take their values from `opencg.yaml`

### Requirement: Rerank needs an endpoint

The pipeline MUST refuse to start when `retrieval.rerank.enabled` is `true` and no `providers.rerank` endpoint is configured.

#### Scenario: Rerank enabled without an endpoint

- **WHEN** `OPENCG__RETRIEVAL__RERANK__ENABLED=true` and `providers.rerank` is absent
- **THEN** loading the configuration fails with an error naming `providers.rerank`

### Requirement: Rerank settings

`retrieval.rerank` SHALL default to `candidates: 20`, `max_chars: 2000` and `timeout_seconds: 30`, each overridable through `OPENCG__RETRIEVAL__RERANK__*`. The pipeline MUST refuse to start when `candidates` is outside 1 to 200, `max_chars` is below 1, or `timeout_seconds` is not above 0.

#### Scenario: Defaults and an override

- **WHEN** the configuration is loaded with `OPENCG__RETRIEVAL__RERANK__CANDIDATES=30` and no other rerank variables
- **THEN** `candidates` is 30, `max_chars` 2000 and `timeout_seconds` 30

#### Scenario: Out-of-range settings refused

- **WHEN** `OPENCG__RETRIEVAL__RERANK__CANDIDATES=0`, or `OPENCG__RETRIEVAL__RERANK__MAX_CHARS=0`, or `OPENCG__RETRIEVAL__RERANK__TIMEOUT_SECONDS=0`
- **THEN** loading the configuration fails naming that setting

### Requirement: Rerank stage

When `retrieval.rerank.enabled` is `true`, the retrieval path SHALL run a rerank stage (span `pipeline.rerank`) after the entitle stage and before compression and assembly. It MUST send only allowed candidates to the reranker, in one call, with the query cut to 1,000 characters and each candidate cut to `retrieval.rerank.max_chars` characters, for scoring only. It MUST order them by rerank score, highest first, keeping fused order between equal scores, and keep the first `top_k`.

#### Scenario: Reranker reorders the allowed candidates

- **WHEN** rerank is on, compression is off, `top_k = 2`, the reranker scores the allowed candidates A, B, C (in fused order) at 0.1, 0.9 and 0.5, and B and C together fit the token budget
- **THEN** the response's fragments are B then C

#### Scenario: The pool brings in a candidate beyond top_k

- **WHEN** rerank is on, compression is off, `retrieval.rerank.candidates = 20`, `top_k = 5`, at least 20 candidates are allowed, the reranker gives the candidate fused 15th the highest score and every other candidate a lower one, and it fits the token budget
- **THEN** that candidate is the first fragment returned

#### Scenario: Denied candidates never reach the reranker

- **WHEN** rerank is on and OPA denies a `confidential:legal` candidate
- **THEN** the request to the rerank endpoint does not contain that candidate's text

#### Scenario: Scoring text is cut, returned text is not

- **WHEN** rerank is on, `retrieval.rerank.max_chars = 100`, and a candidate's text is 300 characters
- **THEN** the reranker receives its first 100 characters
- **AND** its fragment, if kept, carries all 300

#### Scenario: The query is cut for scoring

- **WHEN** rerank is on and the query is 1,500 characters long
- **THEN** the reranker receives the query's first 1,000 characters
- **AND** the returned fragments' text is unchanged

#### Scenario: Ties keep fused order

- **WHEN** the reranker gives two candidates the same score
- **THEN** the one fused higher is returned first

### Requirement: Rerank skips a single candidate

With fewer than two allowed candidates, the rerank stage MUST NOT call the reranker and SHALL pass the candidates on unchanged, adding a `rerank` entry to `usage.by_stage` with its latency and no model or provider. This counts as a completed rerank, not a fallback.

#### Scenario: One allowed candidate skips the call

- **WHEN** rerank is on and only one candidate is allowed
- **THEN** no request is sent to the rerank endpoint
- **AND** that candidate is returned
- **AND** `usage.by_stage` has a `rerank` entry with no model or provider
- **AND** the audit row's `model_versions.reranker` is the configured rerank model

### Requirement: Rerank leaves scores and retrieval order

The rerank stage MUST NOT change a fragment's `score`, which stays the fused score. Fragments MUST be returned in the final order, and the audit row's `candidate_ids` MUST stay in retrieval order.

#### Scenario: Fused scores and candidate order kept

- **WHEN** the reranker reverses the fused order of the allowed candidates
- **THEN** each fragment's `score` equals its fused score
- **AND** the audit row's `candidate_ids` are in fused order

### Requirement: Rerank decisions in the audit row

`candidate_decisions` SHALL hold one decision per candidate. Each candidate the rerank stage cuts MUST appear with `decision = "drop"` and `reason = "rerank_cut"`. Every decision of a candidate that a completed rerank call scored, whatever stage decided it, MUST carry its `rerank_score`; candidates no call scored carry none. When the stage completes without falling back, including a skip, `model_versions.reranker` MUST name the rerank model.

#### Scenario: A cut candidate is audited

- **WHEN** rerank is on, compression is off, `top_k = 2`, the reranker scores the allowed candidates A, B, C at 0.1, 0.9 and 0.5, and B and C fit the token budget
- **THEN** A appears in `candidate_decisions` with `decision = "drop"`, `reason = "rerank_cut"` and `rerank_score = 0.1`
- **AND** B has exactly one decision, `include`, with `rerank_score = 0.9`
- **AND** the audit row's `model_versions.reranker` is the configured rerank model

### Requirement: Rerank stage span

The `pipeline.rerank` span SHALL always record `candidates_in`, `kept`, `cut`, `model`, `provider`, `latency_ms` and `fallback`. After a call that returned scores it MUST also record `tokens_in`, `cost_usd` and `cost_priced`: `cost_priced = true` when the model is priced, and `cost_usd = -1` with `cost_priced = false` when it isn't; after a skip or a fallback, `tokens_in` MUST be 0 and `cost_usd` absent.

#### Scenario: Span attributes after a scored call

- **WHEN** a `/retrieve` call completes with rerank on and a scored rerank call
- **THEN** its `pipeline.rerank` span has `candidates_in`, `kept`, `cut`, `model`, `provider`, `tokens_in`, `cost_usd`, `latency_ms` and `fallback = false`

#### Scenario: Span attributes after a skip

- **WHEN** rerank is on and only one candidate is allowed
- **THEN** the span has `tokens_in = 0`, `fallback = false` and no `cost_usd`

### Requirement: Rerank fallback

When the rerank call fails (an HTTP error, a timeout after `retrieval.rerank.timeout_seconds`, a transport error or an invalid response), the rerank stage SHALL keep the first `top_k` candidates of the rerank pool in fused order, record the others with `decision = "drop"` and `reason = "beyond_top_k"`, and continue the request. A fallback MUST NOT change which candidates the caller is allowed to read.

#### Scenario: Reranker unreachable

- **WHEN** rerank is on, compression is off, `top_k = 2`, the rerank endpoint refuses connections, and the first two allowed candidates of the pool fit the token budget
- **THEN** `/retrieve` responds `200` with those two candidates in fused order

#### Scenario: Invalid rerank response

- **WHEN** the rerank endpoint returns a `results` list that omits one document's index
- **THEN** the stage falls back to fused order

### Requirement: Rerank fallback is visible

On a fallback, the rerank stage SHALL set `fallback = true` and `fallback_reason` on its span, MUST add a `rerank` entry to `usage.by_stage` with its latency and no model or provider, and MUST NOT set `model_versions.reranker` in the audit row.

#### Scenario: Fallback reported

- **WHEN** the rerank stage falls back
- **THEN** the `pipeline.rerank` span has `fallback = true`
- **AND** the audit row has no `model_versions.reranker`

#### Scenario: Fallback leaves cost complete

- **WHEN** the rerank stage falls back and every other stage's model is priced
- **THEN** `usage.cost_complete` is `true`

### Requirement: Rerank and compression latency

Every `/retrieve` call SHALL observe `opencg_stage_latency_seconds{stage="rerank"}` when rerank is on, on scored, skipped and fallback paths alike, and `opencg_stage_latency_seconds{stage="compress"}` when compression is on.

#### Scenario: Both stages timed

- **WHEN** a `/retrieve` call completes with both switches on and the reranker unreachable
- **THEN** `opencg_stage_latency_seconds_count` increases by one for `stage="rerank"` and for `stage="compress"`

### Requirement: Rerank token accounting

A rerank call that returns scores SHALL be accounted as a model call under `stage = "rerank"`: it MUST increment `opencg_tokens_total{stage="rerank",direction="in"}` by its input tokens and `opencg_cost_usd_total` by the cost the price table gives, and MUST add a `rerank` entry to `usage.by_stage` with its model, provider, tokens and cost, so the envelope's totals, `by_provider` and the audit row's cost include it.

#### Scenario: Rerank tokens reach the counters and the envelope

- **WHEN** a rerank call to the shipped `llama-cpp` / `bge-reranker-v2-m3` endpoint, priced at zero, returns `usage.prompt_tokens = 3400`
- **THEN** `opencg_tokens_total{stage="rerank",direction="in"}` increases by 3400
- **AND** `usage.by_stage` has a `rerank` entry with `tokens_in = 3400` and `cost_usd = 0`
- **AND** `usage.total_tokens_in` includes the 3400

#### Scenario: An unpriced reranker is shown as unpriced

- **WHEN** `providers.rerank` names a model with no price row
- **THEN** the `rerank` entry's `cost_usd` is null and `usage.cost_complete` is `false`

### Requirement: Local reranker priced at zero

The shipped `opencg.yaml` MUST price the local reranker (`provider = "llama-cpp"`, `model = "bge-reranker-v2-m3"`) at zero for input and output, with a `source` and an `as_of` date.

#### Scenario: Price row shipped

- **WHEN** the shipped `opencg.yaml` is loaded
- **THEN** the price table has a zero row for `llama-cpp` and `bge-reranker-v2-m3`

### Requirement: Compression stage

When `retrieval.compression.enabled` is `true`, the retrieval path SHALL run a compression stage (span `pipeline.compress`) after the rerank stage, or after the entitle stage when rerank is off, and before assembly, on the candidates in final order. It MUST NOT call a model. The fragments it keeps, any marker included, MUST NOT exceed the token budget as measured by the assemble stage's token estimate.

#### Scenario: Compression without rerank

- **WHEN** compression is on and rerank is off
- **THEN** compression runs on the entitle stage's candidates in fused order

### Requirement: Compression drops duplicates

The compression stage SHALL drop each candidate whose text, case-folded and with whitespace collapsed, equals a higher-ranked candidate's, recorded as `decision = "drop"`, `reason = "duplicate"`.

#### Scenario: Duplicate text is dropped

- **WHEN** compression is on and two allowed candidates have the same text apart from case and spacing
- **THEN** only the higher-ranked one is returned
- **AND** the other appears in `candidate_decisions` with `reason = "duplicate"`

### Requirement: Compression drops whole fragments first

The compression stage SHALL keep each remaining candidate whole, in order, if it fits the remaining token budget, and otherwise drop it whole, recorded as `decision = "drop"`, `reason = "budget_exhausted"`, then continue with the next.

#### Scenario: Whole fragments are dropped before text is cut

- **WHEN** compression is on, the budget is 1000 tokens, and the candidates in order are 600, 600 and 300 tokens
- **THEN** the first and third are returned whole
- **AND** the second appears with `reason = "budget_exhausted"`
- **AND** no fragment is truncated

### Requirement: Compression truncates only when nothing fits

Only when no whole candidate fits and a candidate remains, the compression stage SHALL trim the top-ranked remaining candidate to fit: at the last paragraph break in the allowed text, else the last line break, else the last sentence end (`. `, `? ` or `! `), when that cut keeps at least half of the allowed text, otherwise at the limit, and append ` […]`. Its decision MUST be `include` with `truncated = true` and `original_tokens`.

#### Scenario: Truncation only when nothing fits

- **WHEN** compression is on, the budget is 200 tokens, and every candidate is larger than 200 tokens
- **THEN** exactly one fragment is returned: the top-ranked candidate, cut to fit and ending in ` […]`
- **AND** its decision has `truncated = true`
- **AND** its tokens are at most 200

### Requirement: Compression keeps nothing when no text fits

If not even one character of the top-ranked candidate plus ` […]` fits the budget, the compression stage MUST keep nothing and SHALL record every remaining candidate as `budget_exhausted`.

#### Scenario: A budget too small for any text

- **WHEN** compression is on, `tokens_per_char` is the default 0.25, the budget is 1 token, and the candidates' texts are distinct and longer than four characters
- **THEN** no fragment is returned
- **AND** every candidate appears with `reason = "budget_exhausted"`

### Requirement: Compression reporting

The `pipeline.compress` span SHALL record the integer counts `context_tokens_in`, `context_tokens_out`, `duplicates` (candidates dropped as `duplicate`), `dropped` (candidates dropped as `budget_exhausted`) and `truncated` (0 or 1); `usage.by_stage` MUST gain a `compress` entry with its latency and no model or provider; and the audit row's `retriever_versions` MUST carry `compress = "1"`, even when nothing was dropped.

#### Scenario: Compression span, stage entry and audit marker

- **WHEN** a `/retrieve` call completes with compression on and every candidate fits
- **THEN** its `pipeline.compress` span has each of those attributes
- **AND** `usage.by_stage` has a `compress` entry with zero tokens
- **AND** the audit row's `retriever_versions.compress` is `"1"`
