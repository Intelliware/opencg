## MODIFIED Requirements

### Requirement: Graph reads follow entity entitlement

Every `/graph` route that returns a concept or edge SHALL decide what to return from the entitlement of the entities behind it, using the `opencg.entitlement` decision the entity routes use, once per request and not cached across requests. `GET /graph/traverse` MAY send one second `opencg.entitlement` request (tool `graph.communities`), only after its `graph.traverse` decision and `reachable_ids`, over at most `traverse_community_cap` stored communities of its returned nodes. Principals with the `admin` role MUST NOT bypass the decision.

#### Scenario: One decision per request

- **WHEN** a reader calls `GET /graph/concepts/{id}` for a concept whose neighbourhood cites 40 entities
- **THEN** the pipeline sends exactly one entitlement request, listing those entities

#### Scenario: Admin without the domain role

- **WHEN** a principal with roles `["admin","reader"]` lists concepts
- **THEN** concepts whose only current sources are `confidential:legal` are not returned

#### Scenario: Traverse uses one decision plus a bounded community decision

- **WHEN** a reader calls `GET /graph/traverse` for a concept whose subgraph cites 40 entities and whose returned nodes belong to stored communities
- **THEN** the pipeline sends one `graph.traverse` entitlement request and, after computing `reachable_ids`, at most one `graph.communities` request over at most `traverse_community_cap` stored communities of the returned nodes
- **AND** every other `/graph` read route sends exactly one entitlement request

## ADDED Requirements

### Requirement: Community detection over confirmed edges

The system SHALL group concepts into communities using seeded Louvain over an undirected graph of confirmed, non-tombstoned concepts and the confirmed `relationship_edge` rows between them that have at least one current evidence row. Candidate edges, `concept_link` and `document_link` rows MUST NOT be input. A concept with no such edge SHALL have no community.

#### Scenario: Only confirmed, evidenced edges form communities

- **WHEN** concepts A, B and C are confirmed, A–B is a confirmed edge with current evidence, B–C is a candidate edge, and the job runs
- **THEN** C is in no community, and no stored community contains both B and C because of the candidate edge

#### Scenario: An edge without current evidence is ignored

- **WHEN** a confirmed edge's only evidence row no longer matches its entity's content hash
- **THEN** the job leaves that edge out of its input graph

### Requirement: Deterministic, bounded communities

The same input graph and parameters SHALL give the same partition. A community larger than `graph.communities.max_members` MUST be partitioned again while that shrinks it; a piece still above the cap that repartitioning doesn't shrink SHALL be cut into consecutive chunks of `max_members` by sorted concept ID. Communities smaller than `min_size` SHALL NOT be stored.

#### Scenario: Two runs on the same graph agree

- **WHEN** the job runs twice with `--force` on an unchanged graph
- **THEN** both runs store the same communities with the same members and the same community IDs

#### Scenario: Oversized communities are split

- **WHEN** Louvain returns a community with more members than `max_members`
- **THEN** no stored community has more than `max_members` members

#### Scenario: A clique above the cap is cut by concept ID

- **WHEN** the graph holds a clique of `max_members + 5` concepts, which Louvain keeps whole on repartition
- **THEN** the job terminates and stores a community of the first `max_members` concepts by sorted ID, and the remaining 5 are stored as one more community or dropped below `min_size`

### Requirement: Stable community IDs

A new run SHALL reuse a previous current community's ID for the new community with the highest member overlap, when that Jaccard overlap is at least 0.5. Each previous ID MUST be reused at most once; other communities SHALL get a new random ID.

#### Scenario: A slightly changed community keeps its ID

- **WHEN** a community of ten concepts gains one member between runs
- **THEN** the new run stores it under the same community ID

#### Scenario: A split gives one piece the old ID

- **WHEN** a community splits into two pieces that overlap the old one by 0.6 and 0.4
- **THEN** the first piece keeps the old ID and the second gets a new one

### Requirement: Community runs and the current assignment

Each run SHALL be recorded in `opencg.community_run` with its status, trigger, algorithm, parameters and timings. A successful run MUST become current in one transaction, a failed run SHALL leave the current assignment unchanged, and a run with an unchanged input fingerprint SHALL be recorded as `skipped` unless forced.

#### Scenario: A failed run keeps the previous assignment

- **WHEN** a run fails after writing some rows
- **THEN** the run is recorded as `failed` with its error, and reads still use the previous current run

#### Scenario: An unchanged graph is skipped

- **WHEN** the job runs on a graph whose fingerprint matches the last successful run, without `--force`
- **THEN** the run is recorded as `skipped` and no community rows change

### Requirement: One community run at a time

The job MUST hold a per-tenant Postgres advisory lock while it runs. A trigger that can't take the lock SHALL log and return without writing a run row.

#### Scenario: Concurrent triggers

- **WHEN** the CLI starts `detect-communities` while a scheduled run holds the lock
- **THEN** the CLI reports that a run is in progress and exits without writing rows

### Requirement: Community reads use the caller's connected view

Each community read SHALL decide touched members, intra-community edges and summary sources in one `graph.communities` call (or concept detail's own) using the concept and edge rules. Non-`confirmed` stored members MUST be dropped before computing components and before the whole-community summary check. A view community SHALL be a connected component of at least two remaining visible members joined by visible confirmed edges.

#### Scenario: Hidden members are never listed

- **WHEN** a reader requests a community whose member X has only `confidential:*` current sources
- **THEN** X's ID and name appear nowhere in the response

#### Scenario: Concepts joined only through hidden material are not grouped

- **WHEN** internal concepts A and B share a stored community only through confidential concept X, and a reader requests A's community
- **THEN** the response shows no community containing both A and B

#### Scenario: A visible concept left alone has no community

- **WHEN** a reader's view of a stored community leaves concept A with no visible edge to another visible member
- **THEN** `GET /graph/concepts/{A}/community` returns `200` with `community: null`

### Requirement: Community view IDs

A view community's ID SHALL be `uuid5` of a fixed namespace over the stored community ID and the sorted visible member IDs. Routes MUST NOT return a stored community ID, so a caller can't tell that two view communities came from one stored community.

#### Scenario: Pieces of one stored community are unlinkable

- **WHEN** a reader's view splits a stored community into two view communities
- **THEN** their IDs differ, and neither equals the stored community ID nor shares a prefix derived from it

### Requirement: Community labels from the caller's projection

A view community's label SHALL be the projected names of up to three members with the highest degree inside it, ties broken by name, joined by " · ". The label MUST use only names projected for the caller.

#### Scenario: A label never shows a hidden name

- **WHEN** the stored name of a member was written by a confidential source and a reader's projected name for it comes from a public source
- **THEN** the reader's label uses the public name

### Requirement: Community list route

`GET /graph/communities` (action `graph.read`) SHALL scan the first `graph.communities.list_scan_communities` stored communities of the current run in `community_id` order, sort the window's view communities by visible size, and page them, with `id`, `label`, `size`, `member_ids`, `summary`, `has_more` and `run.finished_at`. `has_more` SHALL count only visible view communities left in the window. Stored size MUST NOT affect order, presence or `has_more`, and no total is returned.

#### Scenario: The list carries no totals

- **WHEN** a reader requests `GET /graph/communities`
- **THEN** the response has no `total`, `community_count`, `concept_count` or `modularity` field, and each `size` counts only that view community's visible members

#### Scenario: No run yet

- **WHEN** no successful run exists
- **THEN** the route returns `200` with an empty `items` list and `run: null`

#### Scenario: Hidden members don't shape the list

- **WHEN** stored communities P and Q each show the reader 3 visible members, P has 400 hidden members and Q none, and both are among the first `list_scan_communities` stored communities
- **THEN** both are listed, and their order and `has_more` are the same as if P had no hidden members

### Requirement: Concept community route and fields

`GET /graph/concepts/{id}/community` (action `graph.read`) SHALL return the concept's view community with projected `nodes`, `edges`, `id`, `label` and `summary`. Traversal nodes and concept detail SHALL carry `community_id`, the view ID or null; traversal SHALL also return `communities` with `id`, `label` and `size` for each referenced view community. Once `communities` reaches `traverse_community_cap`, remaining returned nodes carry `community_id: null` with no cap flag (accepted residual).

#### Scenario: A hidden concept looks missing

- **WHEN** a reader requests the community of a concept they can't see
- **THEN** the response is `404` with `{"detail": "concept not found"}`, the body `GET /graph/concepts/{id}` gives for a missing concept

#### Scenario: Traversal nodes carry view IDs

- **WHEN** a caller traverses from a concept whose community they see
- **THEN** each returned node carries the `community_id` of its view community, or null, and `communities` holds the label and visible size of each referenced view community

#### Scenario: Traversal bounds the extra members it loads

- **WHEN** a traversal's returned nodes touch more than `graph.communities.traverse_community_cap` stored communities
- **THEN** its second decision loads at most that many, picked by returned nodes held, and nodes in the others carry `community_id: null` with no flag

#### Scenario: Hidden material doesn't choose traversal communities

- **WHEN** a hidden candidate node or a community's hidden members would change which communities load if counted
- **THEN** the communities loaded, and every returned node's `community_id`, are the same as without that hidden material

### Requirement: Disabled communities are not read

With `graph.communities.enabled` false, every community read SHALL behave as if no run exists, even when runs are stored: the list returns empty `items` and `run: null`, and `community_id` and `community` are null. `GET /graph/concepts/{id}/community` SHALL still give `404` for a hidden or missing concept and `503` when the decision fails.

#### Scenario: A stored run is ignored when disabled

- **WHEN** a successful run is stored and `OPENCG__GRAPH__COMMUNITIES__ENABLED=false`
- **THEN** `GET /graph/communities` returns empty `items` with `run: null`, `GET /graph/concepts/{id}/community` returns `community: null` for a visible concept, and traverse nodes carry `community_id: null`

#### Scenario: Disabled reads still hide concepts

- **WHEN** communities are disabled and a reader requests the community of a concept they can't see
- **THEN** the response is the same `404` a missing concept gives

### Requirement: Community reads fail closed

A community read whose entitlement decision fails SHALL return `503` with the generic `policy_unavailable` body and no community data.

#### Scenario: OPA is down

- **WHEN** OPA is unreachable and a caller requests `GET /graph/communities`
- **THEN** the response is `503 policy_unavailable` and names no community, concept or entity

### Requirement: Optional community summaries

When `graph.communities.summaries.enabled` is true, a run SHALL summarise up to `max_per_run` of its communities before it becomes current, store each summary under its run, reuse one whose ID and input fingerprint match by copying it, include only edges between prompt members, record with hash and classification every distinct current source or prompt-edge evidence entity, and store `source_count` as the count of distinct `entity_id` rows inserted.

#### Scenario: Summaries are off by default

- **WHEN** the job runs with default configuration
- **THEN** it makes no chat-model call and every `summary` field is null

#### Scenario: Unchanged inputs reuse the summary

- **WHEN** a community's ID and input fingerprint are unchanged since its summary was written
- **THEN** the run makes no chat call for it and counts `outcome="reused"`

### Requirement: Summary visibility

A summary SHALL be returned only when summaries are enabled, it belongs to the current run, the caller's view of its stored community is one view community holding every stored member, its loaded `community_summary_source` rows equal `source_count`, and every source is entitled and current. Otherwise `summary` MUST be null with no flag or count.

#### Scenario: One hidden source hides the summary

- **WHEN** one recorded source of a summary is `confidential:payments` and a reader lacks that role
- **THEN** the reader's response has `summary: null` and no field saying a summary exists

#### Scenario: A changed source hides the summary

- **WHEN** a recorded source entity's content hash changes after the summary was written
- **THEN** no caller sees that summary until a run writes a new one

#### Scenario: Visible names over hidden edge evidence

- **WHEN** a reader is entitled to every member's name source, but an edge line in the summary's prompt has only `confidential:*` evidence entities
- **THEN** the reader's response has `summary: null`

#### Scenario: A removed member hides the summary

- **WHEN** a member whose only sources are `confidential:legal` is tombstoned or demoted after the summary was written
- **THEN** neither a reader nor a caller holding the `legal` role sees that summary until a run writes a new one

#### Scenario: An entity serving as both contribution and evidence is counted once

- **WHEN** one entitled, current entity is both a member's `concept_source` and an intra-community edge's evidence in the prompt
- **THEN** `source_count` counts that `entity_id` once, matches the loaded `community_summary_source` rows, and the summary is returned

#### Scenario: An owner-set member's sources still gate the summary

- **WHEN** a prompt member has an owner-set name and description and only `confidential:*` current sources
- **THEN** a reader without that role gets `summary: null`

#### Scenario: A summary never outlives its run

- **WHEN** a new run reuses a community ID but writes no summary for it, or summaries are disabled while a summary is stored
- **THEN** every caller gets `summary: null` for that community

#### Scenario: A deleted source entity hides the summary

- **WHEN** a recorded source entity is deleted and its source row cascades away
- **THEN** the loaded sources no longer number `source_count`, and `summary` is null

### Requirement: Summary token accounting

Every summary chat call SHALL increment `opencg_tokens_total{stage="graph_community_summary",model,provider,tenant,direction}` and set the input and output token counts and model on its OTel span.

#### Scenario: A summary call is counted

- **WHEN** the job generates one summary
- **THEN** `opencg_tokens_total{stage="graph_community_summary",direction="in"}` and `direction="out"` both increase, and the span carries both token counts

### Requirement: Summaries are best-effort

A summary error or empty answer MUST NOT fail the run. The job SHALL log it, increment `opencg_community_summaries_total{outcome="error"}`, and continue with the next community.

#### Scenario: The chat model fails

- **WHEN** the chat model returns an error for one community
- **THEN** the run still succeeds, other communities are summarised, and the error counter increases by one

### Requirement: Community schema readiness

`/readyz` SHALL name `140_graph_communities.sql` when the community tables are missing.

#### Scenario: Migration not applied

- **WHEN** the pipeline starts against a database without `opencg.community_run`
- **THEN** `/readyz` fails and names `140_graph_communities.sql`

## REMOVED Requirements

### Requirement: Concept clustering for review

**Reason**: Replaced by "Community detection over confirmed edges" and the community read requirements in this change.

**Migration**: Clients read communities from `GET /graph/communities` and `GET /graph/concepts/{id}/community`; `/graph/clusters` stays absent.
