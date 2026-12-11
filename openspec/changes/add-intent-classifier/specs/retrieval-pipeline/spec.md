## ADDED Requirements

### Requirement: Intent classification switch

The pipeline SHALL run an intent stage (stage 2) before hybrid retrieval only when `retrieval.intent.enabled` is true (environment `OPENCG__RETRIEVAL__INTENT__ENABLED`). The switch MUST default to false. With the switch off, the pipeline MUST NOT call the intent model, and the retrieval results, the response and the audit row MUST be the same as without this change.

#### Scenario: Switch off by default

- **WHEN** the pipeline starts with the shipped `opencg.yaml` and no intent variables, and serves a `/retrieve` call
- **THEN** no request is sent to any intent endpoint
- **AND** `usage.by_stage` has no `intent` entry
- **AND** the audit row's `intent_plan` is `{"mvp": "hybrid_only"}`

#### Scenario: Same fragments with the switch off

- **WHEN** the same query is retrieved against the same index before and after this change with the switch off
- **THEN** the returned fragments, their order and their scores are identical

### Requirement: Intent labels and the plan table

The intent stage SHALL produce one label from `lookup`, `conceptual`, `code`, `relational` and `general`, and SHALL take the `RetrievalPlan` (dense weight, keyword weight, graph depth) from `retrieval.intent.plans` for that label. Config loading MUST fail when the table lacks a label, a weight is outside 0 to 4, both weights are 0, or a graph depth is outside 0 to 2.

#### Scenario: Label maps to its configured plan

- **WHEN** the classifier returns `lookup` and the plan table gives `lookup` a dense weight of 0.7 and a keyword weight of 1.3
- **THEN** hybrid retrieval fuses the dense ranking with weight 0.7 and the keyword ranking with weight 1.3

#### Scenario: Invalid plan table refused

- **WHEN** `retrieval.intent.plans.code` sets both weights to 0
- **THEN** loading the config fails with an error naming `retrieval.intent.plans.code`

### Requirement: Weighted fusion executes the plan

Hybrid retrieval SHALL fuse the dense and keyword rankings by reciprocal rank fusion in which each ranking's contribution is multiplied by its plan weight. A leg whose weight is 0 MUST NOT run; for the dense leg this means no query embedding and no vector search. With both weights at 1.0 the fused scores MUST equal those of unweighted fusion.

#### Scenario: Zero dense weight skips the embedding

- **WHEN** a plan has a dense weight of 0 and a keyword weight of 1.0
- **THEN** the embeddings client is not called and the vector index is not searched
- **AND** the `hybrid_retrieval` usage entry records zero embedding tokens

#### Scenario: Equal weights match today's fusion

- **WHEN** fusion runs with weights 1.0 and 1.0
- **THEN** every candidate's fused score equals its score from unweighted fusion

### Requirement: Source preference is a boost

When `retrieval.intent.sources` is configured, the classifier MAY name preferred sources, and the pipeline SHALL keep only names in that map. Each candidate from a preferred source MUST have its fused score multiplied by `retrieval.intent.source_boost`. The plan MUST NOT remove candidates, and MUST NOT apply when the request has a `source` filter.

#### Scenario: Preferred source raised, others kept

- **WHEN** the plan prefers source `wiki`, the boost is 1.5, and candidates come from `wiki` and `git`
- **THEN** each `wiki` candidate's fused score is multiplied by 1.5
- **AND** every `git` candidate is still among the candidates

#### Scenario: Unknown source ignored

- **WHEN** the model's reply names source `hr-drive`, which is not in `retrieval.intent.sources`
- **THEN** the plan has no preferred sources from that name

#### Scenario: Caller's filter wins

- **WHEN** a request sets `filters.source` to `git` and the plan prefers `wiki`
- **THEN** no boost is applied and only `git` candidates are retrieved

### Requirement: Intent skip rules

Before calling the model, the intent stage SHALL use the default plan, with outcome `skipped_long`, when the query is longer than `retrieval.intent.max_query_chars`. Otherwise it SHALL use the intent of the first `retrieval.intent.rules` entry whose pattern matches the query, with outcome `rule`. In both cases the model MUST NOT be called. A rule with an invalid pattern or unknown intent MUST fail config loading.

#### Scenario: Rule chooses the intent

- **WHEN** the first rule has pattern `::` and intent `code`, and the query is `where is Ledger::post defined`
- **THEN** the plan is the `code` plan, the outcome is `rule`, and the intent model is not called

#### Scenario: Long query skipped

- **WHEN** `max_query_chars` is 2000 and the query has 2500 characters
- **THEN** the plan is the default plan, the outcome is `skipped_long`, and the intent model is not called

#### Scenario: Invalid rule refused

- **WHEN** a rule's pattern is `([`
- **THEN** loading the config fails with an error naming that rule

### Requirement: Intent classification fails open

When the intent model times out after `retrieval.intent.timeout_seconds`, raises an error, or replies with content that is not JSON, lacks `intent`, or names an unknown label, the stage SHALL use the built-in default plan: both weights 1.0, no source boost, graph depth 0. The `/retrieve` call MUST succeed as it would with the switch off, and the outcome MUST be `fallback_timeout`, `fallback_error` or `fallback_invalid`.

#### Scenario: Provider error falls back

- **WHEN** the intent endpoint returns HTTP 500
- **THEN** `/retrieve` returns 200 with the fragments it would return with the switch off
- **AND** `opencg_intent_classifications_total{outcome="fallback_error"}` increases by one
- **AND** the `pipeline.intent` span carries an `error.reason` attribute

#### Scenario: Unknown label falls back

- **WHEN** the model replies `{"intent": "transfer_funds"}`
- **THEN** the default plan is used and the outcome is `fallback_invalid`

#### Scenario: Timeout falls back

- **WHEN** the intent model takes longer than `timeout_seconds`
- **THEN** the default plan is used, the outcome is `fallback_timeout`, and the request still succeeds

#### Scenario: Edited general plan doesn't change the fallback

- **WHEN** `retrieval.intent.plans.general` sets a dense weight of 2.0 and the intent model fails
- **THEN** the fallback plan has a dense weight of 1.0

### Requirement: Intent prompt contents

The intent model SHALL receive only a fixed instruction, the five labels, the names and descriptions in `retrieval.intent.sources`, and the caller's query. It MUST NOT receive fragments, catalogue content, the caller's identity or any audit data. The plan MUST NOT widen the request's filters or change entitlement.

#### Scenario: Only the query and configuration sent

- **WHEN** the intent model is called for a query
- **THEN** the recorded request contains the query and the configured labels and source descriptions
- **AND** contains no fragment text, principal, tenant or role

#### Scenario: Plan doesn't bypass entitlement

- **WHEN** a plan boosts a source whose candidates include one the caller may not read
- **THEN** that candidate is denied at entitlement as it would be with the switch off

### Requirement: Intent stage token accounting

A model call by the intent stage SHALL use `stage="intent"`: it MUST emit a `pipeline.intent` span with `model`, `provider`, `tokens_in`, `tokens_out`, `latency_ms` and `cost_usd`, increment `opencg_tokens_total{stage="intent"}` and the cost counters, and add an `intent` entry to `usage.by_stage`. Tokens of a reply that arrived but was invalid MUST be counted.

#### Scenario: Classified call accounted

- **WHEN** the intent model replies with a valid label using 180 input and 6 output tokens
- **THEN** `opencg_tokens_total{stage="intent",direction="in"}` increases by 180 and `direction="out"` by 6
- **AND** the response's `usage.by_stage` has an `intent` entry with those tokens and the model and provider

#### Scenario: Invalid reply still counted

- **WHEN** the intent model replies with text that is not JSON using 180 input and 40 output tokens
- **THEN** those tokens are counted under `stage="intent"` and the outcome is `fallback_invalid`

#### Scenario: Rule outcome has no tokens

- **WHEN** a skip rule chooses the intent
- **THEN** `usage.by_stage` has an `intent` entry with zero tokens and no model
- **AND** `opencg_tokens_total{stage="intent"}` is not incremented

### Requirement: Intent stage observability

With the switch on, every `/retrieve` call SHALL increment `opencg_intent_classifications_total{tenant,intent,outcome}` once, where `outcome` is `classified`, `rule`, `skipped_long`, `fallback_timeout`, `fallback_error` or `fallback_invalid` and `intent` is one of the five labels, or `none` for every fallback and `skipped_long` (never a raw reply), and SHALL observe `opencg_stage_latency_seconds{stage="intent"}`. Fallback warnings MUST NOT log the query text.

#### Scenario: Counter per request

- **WHEN** three `/retrieve` calls are classified as `lookup`
- **THEN** `opencg_intent_classifications_total{intent="lookup",outcome="classified"}` increases by three

#### Scenario: Unknown label counted as none

- **WHEN** the intent model replies with the label `billing`
- **THEN** `opencg_intent_classifications_total{intent="none",outcome="fallback_invalid"}` increases by one and no series has `intent="billing"`

#### Scenario: Fallback log hides the query

- **WHEN** the intent model fails for the query `salary bands for analysts`
- **THEN** the warning names the outcome and the endpoint
- **AND** does not contain the query text

### Requirement: Intent plan in the audit row

With the switch on, the audit row's `intent_plan` SHALL hold `classifier`, `outcome`, `intent`, `rule`, `weights`, `sources` and `graph_depth` in place of `mvp`, keeping other keys such as `routing`, on success rows and error rows written after the stage. A row written before it keeps `{"mvp": "hybrid_only"}`. `model_versions.intent` MUST name the model only when its reply was used. Prompt and raw reply MUST NOT be stored.

#### Scenario: Classified plan recorded

- **WHEN** a request is classified as `lookup` by `gemma4:31b`
- **THEN** the audit row's `intent_plan.intent` is `lookup`, `intent_plan.outcome` is `classified`, and `intent_plan.weights` holds the `lookup` plan's weights
- **AND** `model_versions.intent` is `gemma4:31b`

#### Scenario: Fallback recorded without a model

- **WHEN** the intent model times out
- **THEN** `intent_plan.outcome` is `fallback_timeout`, `intent_plan.weights` is `{"dense": 1.0, "keyword": 1.0}`, and `model_versions` has no `intent` key

#### Scenario: Pre-stage error row unchanged

- **WHEN** the switch is on and the policy engine is unavailable before any stage runs
- **THEN** the `policy_unavailable` audit row's `intent_plan` is `{"mvp": "hybrid_only"}`
- **AND** the intent model is not called

#### Scenario: Routing key kept

- **WHEN** the switch is on, the query is classified as `lookup`, and structured-data routing triggers with outcome `suggested`
- **THEN** `intent_plan` holds the classifier keys and `routing`, and no `mvp` key

### Requirement: Graph depth is advisory

The plan's `graph_depth` SHALL be recorded in the plan and the audit row for a later graph leg to read. This change MUST NOT add graph lookups to retrieval.

#### Scenario: Relational plan adds no graph call

- **WHEN** a query is classified as `relational` with `graph_depth` 1
- **THEN** `intent_plan.graph_depth` is 1
- **AND** retrieval makes no graph query
