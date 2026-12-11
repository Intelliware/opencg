# Roadmap

What openCG plans to build, and what to pick up next. Shipped work is recorded in [`CHANGELOG.md`](./CHANGELOG.md) and [`openspec/changes/archive/`](./openspec/changes/archive/); this file lists only work still to do.

## How to use this roadmap

- **Pick an item** with status `ready`, preferably from **Now**. Check its `Depends on`.
- **Start it:** read the item, the summary at the top of its band and its dependencies; the proposal builds on them and stays within the item's Scope (change the item in the same pull request if it must grow). Run `openspec new change <id>` (the item's heading is the change name), write the proposal, and in the same pull request set the item to `proposed` and add `Owner`.
- **Build it:** once the owner approves the proposal, set the item to `in-progress`.
- **Finish it:** the pull request that runs `openspec archive <id>` deletes the item from this file.
- **Drop or split it:** delete or replace the item and give the reason in the pull request. To abandon a started change, delete its `openspec/changes/<id>/` folder and set the item back to `ready`.
- **Add an item:** open a pull request that adds it to the right band. Ideas from outside start as a [feature proposal issue](https://github.com/Intelliware/opencg/issues/new?template=feature_proposal.yml).
- `make check-roadmap` (part of `make ci-static`) keeps this file and `openspec/changes/` in step. See [CONTRIBUTING](./CONTRIBUTING.md#picking-up-work).

Each item has:
- a heading, which is its kebab-case ID and its OpenSpec change name;
- `Status`: `ready`, `proposed` or `in-progress`;
- `Size`: `S` about a day, `M` under a week, `L` larger (split it first);
- `Capabilities` (from `openspec/specs/`, or `new: <name>`), `Depends on`, and `Source`;
- optionally `Owner` and `Issue`;
- a **Problem** and a **Scope**.

## Now

**Current programme: prove that openCG beats closed book, long context and plain RAG on the same open model, gemma4:31b; the comparison with a frontier model follows.** The items below build a public, reproducible benchmark on gemma4:31b, then raise openCG's score on it, in this order. The frontier-model comparison is `add-frontier-model-benchmark` (Later), which adds a frontier model as a second answering model with its own pre-registration. Every item from `improve-retrieval-basics` on is measured as a benchmark row and kept only if it beats run-to-run noise without raising leaks. An OpenSpec proposal for any of them starts from its item here and from this summary.

- **Arms**, each with the same answering model, prompt and agent loop: A0 closed book (no tools); A1 long context (the documents the persona may read from the question's divisions, corpus and packs; oracle routing); A2 plain RAG (dense top-k over the same chunks, no access control); A2b plain RAG with a classification filter; A3 openCG today; A4 onward, openCG with each improvement.
- **Models:** gemma4:31b, an open model, so the result holds for banks that self-host. A frontier model (Claude Opus 5.5 or its successor) joins in `add-frontier-model-benchmark`.
- **Scored without an LLM judge:** answer accuracy, calculations, confidential leaks, abstention on unanswerable questions, current versus superseded values, citations, and tokens and cost per correct answer.
- **Method**, after NVIDIA's auto-ontology-eval: the same model in every arm, a no-tools control, deterministic scoring, the list of flipped questions, and no headline when more than 5% of outputs are missing. Plus three runs, bootstrap intervals and McNemar's test.
- **Targets**, committed before the first run and revisited after the baseline: at least 15 points over plain RAG overall and 25 on calculations, zero leaks, at least 90% abstention, and at most a quarter of the long-context arm's tokens per correct answer.

### add-showcase-seed-packs

- **Status:** in-progress
- **Size:** L
- **Capabilities:** new: showcase-packs, ingestion, smoke-testing
- **Depends on:** none
- **Source:** owner request (2026-11-12, restated 2026-11-27)

**Problem:** the only seeded data is the smoke fixture, so there is no realistic way to demonstrate openCG's access control, knowledge graph and cost tracing to financial-services audiences.

**Scope:**
- Three fully synthetic packs: wealth, payments and retail banking. Use fictional institutions and people only.
- Policies, procedures, product sheets and runbooks, split across `public`, `internal` and `confidential:<domain>` sources. Ingestion sets classification per run and accepts only `https`, `ssh` or `git` repository URLs.
- Demo personas and roles in the bundled Keycloak.
- `make demo-seed PACK=…` and `make demo-reset`.
- `docs/DEMO.md`: run the stack, connect Claude Code, Claude Desktop and Cursor over MCP, and follow a per-pack script.
- Smoke coverage that each pack ingests and that persona differences hold.

### add-demo-corpus

- **Status:** in-progress
- **Size:** M
- **Capabilities:** new: demo-corpus
- **Depends on:** add-showcase-seed-packs
- **Source:** owner request (2026-11-30)
- **Owner:** `emphilip`

**Problem:** the showcase packs are a small CI fixture (32 documents). They prove the persona split but can't show retrieval picking the right document out of thousands, a dense knowledge graph, or ingestion throughput and cost at volume.

**Scope:**
- A bulk synthetic Juniper Bay corpus in its own repository, [Intelliware/juniper-bay-corpus](https://github.com/Intelliware/juniper-bay-corpus), with:
  - a fact sheet that keeps the generated documents consistent with the showcase packs;
  - a generator;
  - a leak checker: no public or internal document may state a confidential fact;
  - question-and-answer pairs;
  - versioned releases with checksums.
- `make demo-seed CORPUS=juniper-bay@<version>` downloads a pinned release, verifies its checksum and ingests it alongside the packs, with classification per folder.
- The showcase packs and `make demo-smoke` stay as they are; CI never needs the corpus.
- The corpus's question-and-answer pairs are the main evaluation set for `add-benchmark-harness`, and its office formats later test `add-sharepoint-connector`.

### add-benchmark-harness

- **Status:** in-progress
- **Size:** M
- **Capabilities:** new: benchmark
- **Depends on:** add-demo-corpus
- **Source:** benchmark programme (2026-12-01)
- **Owner:** `emphilip`

**Problem:** nothing measures whether openCG answers better than the same model with no documents, with long context, or with plain RAG. There is no golden set, no retrieval or answer scoring, and so no way to show that any change helps.

This item runs gemma4:31b only (the owner decided on 2026-12-07 not to use an Anthropic API key for now), so it shows openCG against closed book, long context and plain RAG on one open model. The comparison with a frontier model alone is `add-frontier-model-benchmark`.

**Scope:**
- A `bench/` runner and `make bench ARMS=… MODELS=…`, run by hand with keys, never in pull-request CI; the docs describe a nightly-sized slice an operator can schedule. One adapter per arm (A0–A3 above), all with the same answering model, prompt and agent loop. The pre-registered plan, the baseline and the confirmatory hypotheses use gemma4:31b on Ollama Cloud only; a Claude Opus 5.5 client stays for exploratory runs outside the plan, which never confirm a hypothesis or keep a change.
- Scorers with no LLM judge: normalised answer match with numeric tolerance, calculation results, leaks (the corpus checker's regex and fragment classification for context; that regex plus a normalised number-and-unit match for answers), abstention, citations of `answer_doc`, tokens, cost and latency per correct answer, and recall@k from the audit row's `candidate_ids`.
- Every question asked as the identity entitled to its answer, and, when that answer is confidential, again as `demo-reader`; entitled answers, reader refusals and unanswerable abstentions are scored separately. Three runs per arm, bootstrap intervals, McNemar's test, the list of flipped questions, and no headline when more than 5% of outputs are missing. Hypotheses and targets are committed before the first run.
- Corpus additions, in the corpus repository: expected values or phrases on every question, for judge-free scoring; about 100 unanswerable questions near real topics, calculations grown to about 100, 40 supersession questions with superseded document versions, 40 synonym and codename questions, and 30 questions across three or more documents.
- Ships with the published baseline scorecard of openCG as it is today.

### improve-retrieval-basics

- **Status:** in-progress
- **Size:** M
- **Capabilities:** retrieval-pipeline, ingestion, mcp-server
- **Depends on:** add-benchmark-harness
- **Source:** benchmark programme code review (2026-12-01)
- **Owner:** `emphilip`

**Problem:** retrieval loses accuracy for avoidable reasons. Keyword search uses the `'simple'` text-search configuration (no stemming) and can return whole-file parent rows that crowd out chunks. Embeddings skip the model's task prefixes and carry no title or heading context. Entitlement runs after the top-k cut with no backfill, so restricted users get fewer results. `filters` is accepted but ignored, and the usage JSON is sent into the model's context.

**Scope:** fix each: exclude parent rows from the lexical leg, an English text-search configuration, nomic query and document prefixes, the document title (from front matter or the first heading) and heading path in the embedded text, entitlement before the cut with overfetch and backfill, working `filters`, and usage kept out of the tool result the model reads. Each retrieval fix gets its own switch and its own development-slice ablation row; the evaluation set is used once, for the change as a whole, under the benchmark's keep rule, so seven fixes don't spend seven looks at it. `filters` and the usage change are tested rather than screened, because no benchmark question exercises them. Keep the change only if it beats run-to-run noise without raising leaks.

### add-rerank-and-compression

- **Status:** ready
- **Size:** M
- **Capabilities:** retrieval-pipeline, model-providers
- **Depends on:** add-benchmark-harness, improve-retrieval-basics
- **Source:** add-foundation 5.6

**Problem:** retrieval skips pipeline stage 5. Fused results go straight to assembly, which only trims to the token budget.

**Scope:** a cross-encoder rerank through a provider adapter, plus token-budget-aware compression that drops whole documents first. Both report per-stage tokens and cost. Measured as a benchmark row against `improve-retrieval-basics`.

### add-graph-entitlement

- **Status:** in-progress
- **Size:** L
- **Capabilities:** knowledge-graph, ingestion, entitlement-audit, smoke-testing, admin-ui
- **Depends on:** none
- **Source:** add-identity-and-opa task 15.10
- **Owner:** `emphilip`

**Problem:** `/graph/*` applies no entitlement. Any caller with `graph.read` (the `reader` role) sees concepts, model-written descriptions and relationships extracted from confidential entities, and the IDs of those entities.

**Scope:** filter concepts, edges, neighbours and traversal results by the entitlement of their source and evidence entities, through the same OPA `entitle` decision the entity routes use. Decide how a concept with mixed sources is shown. Drop a chunk's graph contributions when its content or classification changes, and let `re-extract` refill legacy chunks, since a reclassified chunk otherwise keeps its old confidential contributions. Show a policy outage on the graph pages. Cover it in smoke and e2e for each role.

### add-document-links

- **Status:** ready
- **Size:** M
- **Capabilities:** knowledge-graph, ingestion, mcp-server
- **Depends on:** add-graph-entitlement
- **Source:** benchmark programme (2026-12-01)

**Problem:** links that documents declare (front-matter references such as the corpus's `refers_to`, and Markdown links) never reach the graph, so a methodology and its parameter schedule are unrelated as far as openCG knows. Agents also can't use `traverse_graph`, because no MCP tool finds a concept or document ID.

**Scope:** import declared links as confirmed edges with their source recorded, idempotent on re-ingest, the way `add-ossie-import` will import business terms. Add an MCP lookup tool that resolves a name or document to graph IDs, subject to entitlement.

### add-graph-enriched-retrieval

- **Status:** ready
- **Size:** M
- **Capabilities:** retrieval-pipeline, knowledge-graph
- **Depends on:** add-graph-entitlement, add-document-links
- **Source:** add-foundation 5.5

**Problem:** retrieval does not use the knowledge graph, so related concepts never reach the agent unless their text matches.

**Scope:** enrich candidates with catalogue metadata and one hop of confirmed graph context, within the token budget and subject to entitlement. This is what lets a calculation question reach both the methodology and its parameter schedule; measured on the benchmark's calculation and multi-hop questions.

### add-answerability-check

- **Status:** ready
- **Size:** M
- **Capabilities:** retrieval-pipeline, mcp-server
- **Depends on:** add-benchmark-harness
- **Source:** auto-ontology evaluation (2026-11-27)

**Problem:** retrieval always returns its best fragments, even when nothing in the catalogue covers the question, so agents answer from weak context instead of saying they can't.

**Scope:** a coverage signal on `retrieve_for_context` (and possibly a separate `check_answerable` tool) that reports which parts of the question have support and how strong it is. The signal comes from retrieval scores and graph matches, with no extra model call by default. Measured on the benchmark's unanswerable questions: the target is at least 90% abstention, with no drop in accuracy on answerable ones.

### add-supersession-aware-retrieval

- **Status:** ready
- **Size:** S
- **Capabilities:** retrieval-pipeline, knowledge-graph
- **Depends on:** add-benchmark-harness
- **Source:** benchmark programme (2026-12-01)

**Problem:** when a document is replaced by a newer version, both compete in retrieval, so an agent can quote a superseded value (for example an old fee) next to the current one.

**Scope:** honour `supersedes` edges and declared `superseded_by` metadata: leave superseded versions out by default (or rank them below their replacement when asked for history), and say which version answered. Measured on the benchmark's supersession questions.

### add-public-benchmarks

- **Status:** ready
- **Size:** M
- **Capabilities:** new: benchmark
- **Depends on:** add-benchmark-harness
- **Source:** benchmark programme (2026-12-01)

**Problem:** results on our own synthetic corpus alone invite the criticism that we chose the ground. Open-source credibility needs public datasets others already trust.

**Scope:** add public datasets to the harness, after confirming their licences: MultiHop-RAG for multi-hop answers and null (unanswerable) questions across all arms, and a BEIR finance set (FiQA) for retrieval-only scores (nDCG@10, recall@k) against the plain-RAG baseline. Scripts download them; nothing is vendored. Text-to-SQL sets stay out: they are auto-ontology's lane.

### add-comparison-demo

- **Status:** ready
- **Size:** S
- **Capabilities:** showcase-packs, new: benchmark
- **Depends on:** add-benchmark-harness, add-frontier-model-benchmark, add-graph-enriched-retrieval, add-answerability-check, add-supersession-aware-retrieval
- **Source:** benchmark programme (2026-12-01)

**Problem:** the demo shows the persona split, but not why openCG beats a frontier model alone or plain RAG. Only `add-frontier-model-benchmark` measures a frontier model alone; the gemma4:31b baseline compares openCG with the same open model alone.

**Scope:** a scripted, recordable demo on Juniper Bay: the same question in three tabs (a frontier model alone, plain RAG, openCG with its audit trail and citations) for four scenes: a calculation that needs a methodology and its parameter schedule, a confidential question asked by two personas, a superseded value, and a question the corpus doesn't cover. It ends on the benchmark scorecards (the gemma4:31b baseline and the frontier-model extension) and the commands to rerun them. A section in `docs/DEMO.md`.

### add-structured-data-routing

- **Status:** ready
- **Size:** M
- **Capabilities:** mcp-server, retrieval-pipeline
- **Depends on:** add-answerability-check
- **Source:** auto-ontology evaluation (2026-11-27)

**Problem:** openCG covers documents and code; questions about numbers in databases need a text-to-SQL layer such as auto-ontology, and agents must pick the right server themselves.

**Scope:** configure an external MCP server for structured data. Return a routing hint, or forward the question, when coverage shows a data question. Identity is propagated; nothing is forwarded without configuration. Shown as a joint demo with auto-ontology, not a contest: SQL accuracy is its lane.

### restrict-dynamic-client-registration

- **Status:** ready
- **Size:** S
- **Capabilities:** identity-access
- **Depends on:** none
- **Source:** add-identity-and-opa task 15.9

**Problem:** the bundled Keycloak allows anonymous dynamic client registration in every environment, so anyone who can reach it can register an OAuth client.

**Scope:** turn anonymous registration off in staging and production, or cap it with trusted hosts and a client limit. Document how operators register MCP clients instead.

### split-keycloak-env

- **Status:** ready
- **Size:** S
- **Capabilities:** identity-access
- **Depends on:** none
- **Source:** add-identity-and-opa task 15.8

**Problem:** Keycloak's admin and database secrets sit in the shared `.env` that every service loads.

**Scope:** move them into their own env file that only the Keycloak service reads. Update `.env.example`, OPERATIONS and the dev-only guards.

### isolate-smoke-fixtures

- **Status:** ready
- **Size:** S
- **Capabilities:** smoke-testing
- **Depends on:** none
- **Source:** add-identity-and-opa verification (2026-11-23)

**Problem:** leftover smoke fixtures with identical text can push the current run's documents out of the top results, so smoke fails intermittently on long-lived stacks.

**Scope:** use run-unique query text and content, and clean up fixtures from earlier runs at the start of a run.

## Next

### add-connector-framework

- **Status:** ready
- **Size:** M
- **Capabilities:** ingestion
- **Depends on:** none
- **Source:** add-foundation 10.1, 10.7; split from add-confluence-connector

**Problem:** git is hard-wired as the only source, so every new connector would reinvent fetching, change detection, scheduling and status.

**Scope:** a connector interface (`discover`, `fetch`, `list_changes`, `chunk`, `metadata`), scheduled runs with retry and backoff, per-source classification, connector status for `/connectors` and the admin UI, and the git connector moved onto it. Fixture-based tests every connector reuses.

### tombstone-deleted-git-files

- **Status:** ready
- **Size:** S
- **Capabilities:** ingestion
- **Depends on:** none
- **Source:** add-foundation 10.2; PR #7 review (2026-11-30)

**Problem:** re-ingesting a git repository adds and updates documents but never tombstones those whose files were deleted or renamed, so retrieval keeps serving content that no longer exists in the source.

**Scope:** after a successful run, tombstone (audited, like any other) every live entity from that repository whose file is no longer in the tree, including the chunks under it; report the count in the run summary. Tests for delete, rename and an unchanged re-run.

### upgrade-graphifyy

- **Status:** ready
- **Size:** S
- **Capabilities:** ingestion, knowledge-graph
- **Depends on:** none
- **Source:** Dependabot alert 109 (GHSA-pcc4-rvhr-2pr8), PR #22 (2026-12-09)

**Problem:** the pinned graphifyy (`>=0.8,<0.9`) has a Fortran-extractor flaw that lets an untrusted repository read and exfiltrate host files during `make ingest-git`. The fix, 0.9.70, can't be taken as a plain bump: 0.9 builds code-symbol IDs from the absolute path of the temporary checkout, so every re-ingest of the same repository would mint new IDs, duplicating entities and orphaning confirmed graph concepts (`test_extract_code_symbol_ids_are_stable` fails).

**Scope:** move to graphifyy `>=0.9.70`, and keep code-symbol IDs stable across checkouts by deriving them from repository-relative paths. If 0.9 can't do that, normalise its IDs before they're stored. Confirm the upgrade blocks the advisory's host-file read with a test fixture repository. Update the `adopt-graphifyy` contract where 0.9's output differs. The stable-ID test and the smoke code-graph check must pass.

### add-sharepoint-connector

- **Status:** ready
- **Size:** M
- **Capabilities:** ingestion
- **Depends on:** add-connector-framework
- **Source:** roadmap review (2026-11-27): banks and wealth firms mostly keep documents in SharePoint and Microsoft 365

**Problem:** the most common document store in financial services can't be ingested.

**Scope:** a SharePoint Online connector on the framework using Microsoft Graph with app-only auth: incremental sync by delta query, Office and PDF text extraction, and classification per site or library, optionally mapped from sensitivity labels.

### add-provider-adapters

- **Status:** ready
- **Size:** M
- **Capabilities:** model-providers
- **Depends on:** none
- **Source:** add-foundation 6.1, 6.3–6.5, 6.7

**Problem:** only Ollama (local and Cloud) adapters exist.

**Scope:** provider protocols, a registry resolving `provider:model`, Anthropic and OpenAI-compatible adapters with usage accounting, and recorded-response tests.

### add-audit-search

- **Status:** ready
- **Size:** S
- **Capabilities:** entitlement-audit, admin-ui
- **Depends on:** none
- **Source:** add-foundation 12.3, 12.5

**Problem:** the audit API offers only recent rows and lookup by ID. The `legal_hold` flag exists in the schema, but nothing can set it.

**Scope:** filter by correlation ID, principal, time, entity and tool, and add an admin action to set legal hold.

### add-ossie-import

- **Status:** ready
- **Size:** M
- **Capabilities:** knowledge-graph
- **Depends on:** none
- **Source:** auto-ontology evaluation (2026-11-27)

**Problem:** organisations that already model business terms (for example with NVIDIA auto-ontology) have to re-derive them from documents, and the two graphs drift.

**Scope:** import Apache Ossie semantic-model YAML as confirmed concepts and relationships, with their source recorded. Re-importing is idempotent. Export can follow later.

### add-domain-ontology

- **Status:** in-progress
- **Size:** M
- **Capabilities:** knowledge-graph, ingestion
- **Depends on:** add-graph-entitlement
- **Source:** owner review of the graph screens (2026-12-08); open-source ontology landscape review (2026-12-08)
- **Owner:** `emphilip`

**Problem:** the graph is a flat list of extracted names joined by generic relations. Concepts have no kind (system, product, control, policy and so on), so nobody can browse a domain's vocabulary. They can't be tied to the code, documents or services that implement or describe them. Apart from edge evidence, nobody can trace where a concept came from.

**Scope:** concept kinds induced automatically from each newly ingested source, as candidates an owner confirms; kind-aware extraction that annotates by default and can be made strict; lineage records (shaped after W3C PROV-O) for every concept, kind, edge and link, back to the source document and revision; typed links from concepts to catalogue entities, code symbols and external services; the API, route actions and tests. No Turtle, admin UI or seed ontology: those are the three items below.

### add-ontology-turtle-io

- **Status:** ready
- **Size:** M
- **Capabilities:** knowledge-graph
- **Depends on:** add-domain-ontology
- **Source:** owner request (2026-12-08); open-source ontology landscape review (2026-12-08)

**Problem:** an organisation that already has an ontology, or wants to curate one in standard tools such as Protégé, can't load it into openCG or get openCG's ontology back out.

**Scope:** import and export Turtle with RDFLib, mapping SKOS concepts, labels and hierarchy, OWL classes as kinds and PROV-O as lineage. Import validates with pySHACL, previews the changes as a dry run, is idempotent by IRI and records itself as a lineage activity. Export writes confirmed kinds, concepts, links and lineage. `add-ossie-import` should reuse the same mapping.

### add-ontology-admin-ui

- **Status:** ready
- **Size:** M
- **Capabilities:** admin-ui
- **Depends on:** add-domain-ontology
- **Source:** owner review of the graph screens (2026-12-08)

**Problem:** the graph pages show a force-directed map and a flat concept list, so the domain's vocabulary, its kinds and its lineage are invisible to the people who curate it.

**Scope:** a list-first concept browser grouped by kind; a concept page with definition, aliases, kind, broader and narrower concepts, links and its lineage trail; kind review (confirm, rename, merge); link editing; and, once `add-ontology-turtle-io` lands, Turtle upload with the dry-run preview. Storybook and e2e coverage.

### add-confluence-connector

- **Status:** ready
- **Size:** M
- **Capabilities:** ingestion
- **Depends on:** add-connector-framework
- **Source:** add-foundation 10.3; deferred reason in `services/ingestion`

**Problem:** teams that keep their knowledge in Confluence can't ingest it.

**Scope:** a Confluence connector on the framework: incremental sync, storage-format-to-text conversion with the storage format kept in metadata, and classification per space.

### add-log-aggregation

- **Status:** ready
- **Size:** M
- **Capabilities:** observability
- **Depends on:** none
- **Source:** add-observability-stack task 9.4a; add-foundation 13.1

**Problem:** traces and metrics are in the overlay, but logs are not, so there is no jump from a trace to its log lines.

**Scope:** structured JSON logs with `trace_id` and `correlation_id` from every service, Loki in the observability overlay, and trace-to-logs links in Grafana.

## Later

### add-intent-classifier

- **Status:** ready
- **Size:** M
- **Capabilities:** retrieval-pipeline, model-providers
- **Depends on:** none
- **Source:** add-foundation 5.3

**Problem:** pipeline stage 2 is skipped, so every query gets the same retrieval plan.

**Scope:** classify intent through a provider adapter into a `RetrievalPlan` (sources, weights, graph depth), with skip rules, token accounting and the plan recorded in the audit row.

### add-custom-api-connector

- **Status:** ready
- **Size:** M
- **Capabilities:** ingestion
- **Depends on:** add-connector-framework
- **Source:** add-foundation 10.4

**Problem:** internal systems that expose JSON APIs can't be ingested.

**Scope:** a YAML-configured HTTP connector with JSONPath extraction and field mapping, built on the connector framework.

### add-web-indexer

- **Status:** ready
- **Size:** M
- **Capabilities:** ingestion
- **Depends on:** add-connector-framework
- **Source:** add-foundation 10.5

**Problem:** public and intranet web pages can't be ingested.

**Scope:** an allow-listed crawler that respects robots.txt and nofollow, resolves canonical URLs and skips binaries.

### add-background-enrichment

- **Status:** ready
- **Size:** L
- **Capabilities:** new: background-enrichment, catalog-store, knowledge-graph
- **Depends on:** none
- **Source:** add-foundation 8.3, 11.1–11.4, 11.6

**Problem:** nothing happens after ingest: freshness is never updated and relationships are only extracted once.

**Scope:** a worker runtime on Valkey, a change-driven worker on ingest events, a freshness sweep that drives `freshness_state`, and scheduled relationship inference.

### add-usage-feedback

- **Status:** ready
- **Size:** M
- **Capabilities:** mcp-server, catalog-store
- **Depends on:** add-background-enrichment
- **Source:** add-foundation 2.2 (usage signals), 4.6, 11.5

**Problem:** the `submit_feedback` MCP tool is advertised but returns "not implemented", so the system can't learn from use.

**Scope:** store feedback as usage signals, aggregate a usage score, and make it available to ranking.

### add-audit-replay

- **Status:** ready
- **Size:** M
- **Capabilities:** entitlement-audit, vector-index
- **Depends on:** none
- **Source:** add-foundation 5.10, 9.4, 12.4, 12.6

**Problem:** audit rows record what was returned, but a decision can't be reconstructed: `vector_snapshot_id` is always null and there is no replay.

**Scope:** record vector snapshots per request, and add a replay endpoint that rebuilds the context from stored versions and reports any divergence.

### add-audit-partitions

- **Status:** ready
- **Size:** S
- **Capabilities:** entitlement-audit
- **Depends on:** none
- **Source:** add-foundation 2.2; README known issue

**Problem:** every audit row lands in the default partition.

**Scope:** pre-create weekly partitions on a schedule and document retention.

### add-graph-communities

- **Status:** ready
- **Size:** M
- **Capabilities:** knowledge-graph, admin-ui
- **Depends on:** none
- **Source:** add-foundation 7.5

**Problem:** the graph has no higher-level structure for browsing or summarising.

**Scope:** a scheduled community-detection job over confirmed edges, with stored assignments shown in the graph map.

### add-fibo-seed

- **Status:** ready
- **Size:** S
- **Capabilities:** knowledge-graph
- **Depends on:** add-ontology-turtle-io
- **Source:** open-source ontology landscape review (2026-12-08)

**Problem:** a bank starting with openCG has to wait for kinds to be induced from its own documents, when an open financial ontology already covers much of its vocabulary.

**Scope:** an optional seed of selected FIBO (Financial Industry Business Ontology, MIT licence) modules loaded through Turtle import, mapped onto induced kinds, and measured on the Juniper Bay corpus against induction alone.

### add-vector-projection

- **Status:** ready
- **Size:** M
- **Capabilities:** admin-ui, vector-index
- **Depends on:** none
- **Source:** add-foundation 14.4

**Problem:** vector neighbourhoods are shown only as ranked lists.

**Scope:** a 2D projection (for example UMAP) of a neighbourhood in `/vectors`, computed by a small sidecar.

### add-local-prod-profile

- **Status:** ready
- **Size:** M
- **Capabilities:** new: deployment
- **Depends on:** none
- **Source:** add-foundation 15.2, 15.3

**Problem:** compose has a single `dev` profile with built images and no hot reload, and there is no production-shaped local profile.

**Scope:** a source-mounted `dev` profile with hot reload, and a `local-prod` profile with built images, restricted ports and production guards on.

### add-helm-chart

- **Status:** ready
- **Size:** L
- **Capabilities:** new: deployment
- **Depends on:** add-local-prod-profile
- **Source:** auto-ontology evaluation (2026-11-27)

**Problem:** openCG runs only under Docker Compose.

**Scope:** a Helm chart for Kubernetes with external Postgres, Qdrant, Valkey and OIDC, published from CI.

### add-alerting

- **Status:** ready
- **Size:** M
- **Capabilities:** observability
- **Depends on:** add-log-aggregation
- **Source:** add-observability-stack non-goals; README "Not in v0"

**Problem:** dashboards exist but nothing alerts on errors, latency or cost.

**Scope:** Prometheus alert rules and Grafana contact points in the overlay for provider errors, policy-unavailable responses, latency and daily cost.

### add-observability-negative-checks

- **Status:** ready
- **Size:** S
- **Capabilities:** observability, smoke-testing
- **Depends on:** none
- **Source:** add-observability-stack task 7.3

**Problem:** the overlay smoke checks were never shown to fail on a broken config.

**Scope:** scripted runs that break the config deliberately (Tempo exporter removed, ingestion `/metrics` unmounted) and confirm smoke goes red, then green.

### add-durable-ingestion-runs

- **Status:** ready
- **Size:** S
- **Capabilities:** ingestion, admin-ui
- **Depends on:** none
- **Source:** `services/ingestion/src/opencg_ingestion/runs.py`; admin UI ingestion page

**Problem:** ingestion run history is kept in memory and lost on restart.

**Scope:** store runs in Postgres and show their history in `/ingestion`.

### add-multi-tenancy

- **Status:** proposed
- **Owner:** `emphilip`
- **Size:** L
- **Capabilities:** identity-access, catalog-store, vector-index, entitlement-audit, knowledge-graph, ingestion, smoke-testing, admin-ui
- **Depends on:** add-graph-entitlement
- **Source:** README "Not in v0"

**Problem:** a tenant comes from the token, but data is not fully isolated per tenant across every store and route.

**Scope:** tenant isolation in Postgres, Qdrant, the graph and ingestion on every route, a configured tenant list, database and policy backstops, and tests proving that no data crosses tenants. Tenant administration and row-level security moved to `add-tenant-administration` and `add-tenant-row-security` (design D9).

### add-tenant-administration

- **Status:** ready
- **Size:** M
- **Capabilities:** identity-access, catalog-store, vector-index, knowledge-graph, admin-ui
- **Depends on:** add-multi-tenancy
- **Source:** split from add-multi-tenancy (design D9)

**Problem:** tenants are a static configured list; there is no way to add, disable or delete one at runtime, and the relationship vocabulary and configuration are shared by every tenant.

**Scope:** a tenant table with create, disable and delete (including Qdrant point and graph clean-up), per-tenant configuration and vocabulary, tenant-scoped OPA data, an admin UI tenant view, and a decision on collections per tenant.

### add-tenant-row-security

- **Status:** ready
- **Size:** M
- **Capabilities:** catalog-store, knowledge-graph, entitlement-audit
- **Depends on:** add-multi-tenancy
- **Source:** split from add-multi-tenancy (design D9)

**Problem:** the tenant boundary in Postgres rests on application scoping and composite foreign keys; the database does not itself refuse a read of another tenant's rows.

**Scope:** row-level security with `FORCE ROW LEVEL SECURITY` on every tenant table, a non-owner application role, the tenant set per transaction, and tests proving that a query without the tenant setting returns nothing.

### add-contributor-guides

- **Status:** ready
- **Size:** S
- **Capabilities:** new: documentation
- **Depends on:** none
- **Source:** add-foundation 16.2–16.4, 16.6

**Problem:** there is no architecture narrative and no guide for adding a connector or a model provider.

**Scope:** `docs/ARCHITECTURE.md` with the reference architecture diagram, `docs/CONNECTORS.md` and `docs/MODEL_PROVIDERS.md`.

### add-frontier-model-benchmark

- **Status:** ready
- **Size:** M
- **Capabilities:** benchmark
- **Depends on:** add-benchmark-harness
- **Source:** owner decision (2026-12-07)

**Problem:** the benchmark runs on gemma4:31b only, so it shows openCG against closed book, long context and plain RAG on one open model, but not whether openCG beats a frontier model used alone, the comparison the Now programme says follows.

**Scope:** add a frontier model (Claude Opus 5.5 or its successor) as a second answering model, reached through Amazon Bedrock, Google Vertex AI or a direct API key, with no refusal fallbacks. Run arms A0–A3 on it as its own pre-registered extension: its hypotheses, Holm family and keep-rule margins recomputed for two models, reviewed by a statistician before they land on `main`, its own cost gate and budget approval, and its own baseline scorecard beside the gemma one. Decide whether later keep decisions must then hold on both models.
