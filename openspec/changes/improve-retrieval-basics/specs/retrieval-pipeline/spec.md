## MODIFIED Requirements

### Requirement: Entitlement enforcement at assembly

The retrieval path SHALL run an entitle stage (span `pipeline.entitle`) between hybrid retrieval and assemble. It MUST send all candidates to the `opencg.entitlement` policy in one request, remove every denied candidate, and only then apply the token budget, so denied candidates never consume budget. The span MUST record `candidates_in`, `denied`, `policy_revision` and `latency_ms`. The assemble stage MUST NOT contain role or classification rules of its own.

When `retrieval.basics.entitle_backfill` is on (the default), hybrid retrieval MUST return up to `min(top_k × retrieval.entitle_overfetch, 200)` fused candidates, and the entitle stage MUST keep the first `top_k` allowed candidates in fused order. Allowed candidates beyond `top_k` MUST be recorded in the audit row's decisions with `decision = "drop"` and `reason = "beyond_top_k"`. The span MUST also record `requested`, `allowed` and `short`, where `short` is `top_k` minus the number kept, floored at zero.

`/retrieve` MUST reject a `top_k` outside 1 to 200 with HTTP 422, and the MCP tool MUST reject it as invalid arguments before calling the pipeline. Hybrid retrieval MUST NOT return more than 200 candidates, whether `retrieval.basics.entitle_backfill` is on or off.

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

- **WHEN** a principal without the `payments` role retrieves with `top_k = 10`, the ten best fused candidates include four classified `confidential:payments`, and at least ten allowed candidates exist among the overfetched candidates
- **THEN** the entitle stage keeps ten allowed candidates
- **AND** exactly one OPA request is sent
- **AND** the span records `short = 0`

#### Scenario: Not enough allowed candidates

- **WHEN** only six allowed candidates exist among the overfetched candidates and `top_k = 10`
- **THEN** the entitle stage keeps six candidates
- **AND** the span records `short = 4`

#### Scenario: Allowed overflow is audited

- **WHEN** more than `top_k` overfetched candidates are allowed
- **THEN** each allowed candidate beyond `top_k` appears in the audit row's `candidate_decisions` with `decision = "drop"` and `reason = "beyond_top_k"`

#### Scenario: top_k outside the range is rejected

- **WHEN** a `/retrieve` call asks for `top_k = 250` or `top_k = 0`
- **THEN** the pipeline responds with HTTP 422
- **AND** no OPA request is sent

#### Scenario: The candidate cap holds with backfill off

- **WHEN** a `/retrieve` call asks for `top_k = 200` with backfill off
- **THEN** hybrid retrieval returns at most 200 candidates
- **AND** the one OPA request decides at most 200 candidates

## ADDED Requirements

### Requirement: Keyword retrieval over chunks with English text search

The lexical leg of hybrid retrieval SHALL search only live rows that are not whole-document rows with indexed chunks. It SHALL match a row when the row's English-configured, title-weighted text-search vector matches **any** of the query's lexemes, each used exactly as the English configuration produced it, or when the trigram fallback matches.

When `retrieval.basics.lexical_chunks_only` or `retrieval.basics.english_fts` is off, the leg MUST behave as before for that aspect.

#### Scenario: Whole-document rows are not returned

- **WHEN** a file's text matches the query and its chunks are indexed
- **THEN** the lexical leg may return the file's chunks
- **AND** it never returns the file's whole-document row

#### Scenario: Stemmed match

- **WHEN** the query is "mortgage rates" and a chunk contains "mortgage rate" but not "rates"
- **THEN** the lexical leg returns that chunk

#### Scenario: Any term matches

- **WHEN** the query is a full question of twelve words and a chunk contains four of its terms
- **THEN** the lexical leg returns that chunk

#### Scenario: URL and path lexemes match as they are

- **WHEN** the query is `https://example.com/a/b?key=foo` and a chunk contains that URL
- **THEN** the lexical leg returns that chunk through full-text search

### Requirement: Keyword search indexes

The English text-search vector MUST be the stored column `opencg.entity.search_tsv`, created by `080_retrieval_fts.sql`. `/readyz` MUST report that script as missing when the column is absent. The trigram fallback MUST test the bare `body` and `title` columns, so their trigram indexes apply.

#### Scenario: One index scan per condition

- **WHEN** Postgres plans the keyword query on a large tenant
- **THEN** the plan can combine `entity_search_tsv_ix`, `entity_body_trgm_ix` and `entity_title_trgm_ix` without a sequential scan

#### Scenario: Old volume

- **WHEN** the pipeline starts against a database without `opencg.entity.search_tsv`
- **THEN** `/readyz` is not ready and names `080_retrieval_fts.sql`

### Requirement: Keyword ranking by distinct terms

With `retrieval.basics.english_fts` on, the lexical leg SHALL rank matches first by the number of distinct query lexemes they contain, then by `ts_rank_cd`, with the title weighted above the body. Repeating one query term MUST NOT rank a row above a row containing more distinct query terms.

#### Scenario: More terms rank higher

- **WHEN** the query is a full question of twelve words, one chunk contains four of its terms and another contains six
- **THEN** the chunk with six terms ranks above the other, all else equal

#### Scenario: Repeating a term does not beat a second term

- **WHEN** the query is "returned cheque fee", one chunk's body is "fee fee fee fee" and another's is "the fee for a returned cheque"
- **THEN** the second chunk ranks above the first

### Requirement: Retrieval filters

`/retrieve` SHALL apply `filters` to both legs before ranking. The accepted keys are `source` and `classification`, each a string or a list of strings. Any other key, or a value of another type, MUST be rejected with HTTP 422 and `code = "invalid_arguments"` before any retrieval runs. Filters only narrow the search; entitlement still applies to every candidate.

#### Scenario: Classification filter

- **WHEN** a caller retrieves with `filters = {"classification": "public"}`
- **THEN** every returned fragment has classification `public`

#### Scenario: Filter cannot widen access

- **WHEN** a principal without the `legal` role retrieves with `filters = {"classification": "confidential:legal"}`
- **THEN** no fragment is returned
- **AND** the audit row records the denied candidates

#### Scenario: Unknown filter key

- **WHEN** a caller retrieves with `filters = {"owner": "x"}`
- **THEN** the response is 422 with `code = "invalid_arguments"`
- **AND** no embedding call is made

### Requirement: Query embedding profile

When `retrieval.basics.query_prefix` is on, the dense leg SHALL embed `embeddings.profile.query_prefix` followed by the query, and the admin vector search endpoint SHALL embed its query the same way.

#### Scenario: Prefixed query

- **WHEN** the profile is `nomic-v1` and the query is "NSF fee"
- **THEN** the embedding request's input is `search_query: NSF fee`

### Requirement: Embedding profile mismatch count

Whatever `retrieval.basics.query_prefix` says, the dense leg SHALL count dense hits whose payload `embed_profile` is missing or differs from `embeddings.profile.name`, or whose `embed_profile_fingerprint` differs from the fingerprint of the configured document prefix and template. It SHALL record the count as the span attribute `profile_mismatch`, and increment `opencg_retrieval_profile_mismatch_total` by it. A non-zero count MUST NOT fail the request.

#### Scenario: Half re-embedded index

- **WHEN** three of the dense hits were embedded under an older profile
- **THEN** the `pipeline.hybrid_retrieval` span records `profile_mismatch = 3`
- **AND** the request succeeds

#### Scenario: Template edited under the same name

- **WHEN** the document template is edited, the profile name is kept, and the index has not been re-embedded
- **THEN** every dense hit embedded before the edit counts towards `profile_mismatch`
