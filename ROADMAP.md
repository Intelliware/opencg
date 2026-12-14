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

- **Arms**, each with the same answering model, prompt and agent loop: A0 closed book (no retrieval tool); A1 long context (the documents the persona may read from the question's divisions, corpus and packs; oracle routing); A2 plain RAG (dense top-k over the same chunks, no access control); A2b plain RAG with a classification filter; A3 openCG today; A4 onward, openCG with each improvement.
- **Models:** gemma4:31b, an open model, so the result holds for banks that self-host. A frontier model (Claude Opus 5.5 or its successor) joins in `add-frontier-model-benchmark`.
- **Scored without an LLM judge:** answer accuracy, calculations, confidential leaks, abstention on unanswerable questions, current versus superseded values, citations, and tokens and cost per correct answer.
- **Method**, after NVIDIA's auto-ontology-eval: the same model in every arm, a closed-book control with no retrieval tool, deterministic scoring, the list of flipped questions, and no headline when more than 5% of outputs are missing. Plus three runs, bootstrap intervals and McNemar's test.
- **Targets**, committed before the first run and revisited after the baseline: at least 15 points over plain RAG overall and 25 on calculations, zero leaks, at least 90% abstention, and at most a quarter of the long-context arm's tokens per correct answer.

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

### add-rerank-and-compression

- **Status:** in-progress
- **Size:** M
- **Capabilities:** retrieval-pipeline, model-providers
- **Depends on:** add-benchmark-harness, improve-retrieval-basics
- **Source:** add-foundation 5.6
- **Owner:** `emphilip`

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

- **Status:** in-progress
- **Size:** M
- **Capabilities:** knowledge-graph, ingestion, mcp-server, entitlement-audit
- **Depends on:** add-graph-entitlement
- **Source:** benchmark programme (2026-12-01)
- **Owner:** `emphilip`

**Problem:** links that documents declare (front-matter references such as the corpus's `refers_to`, and Markdown links) never reach the graph, so a methodology and its parameter schedule are unrelated as far as openCG knows. Agents also can't use `traverse_graph`, because no MCP tool finds a concept or document ID.

**Scope:** import declared links as confirmed edges with their source recorded, idempotent on re-ingest, the way `add-ossie-import` will import business terms. Add an MCP lookup tool that resolves a name or document to graph IDs, subject to entitlement. The admin UI's entity page shows a document's declared links as "Related documents", resolved to entities and subject to entitlement.

### add-graph-enriched-retrieval

- **Status:** ready
- **Size:** M
- **Capabilities:** retrieval-pipeline, knowledge-graph
- **Depends on:** add-graph-entitlement, add-document-links, add-answerability-check
- **Source:** add-foundation 5.5

**Problem:** retrieval does not use the knowledge graph, so related concepts never reach the agent unless their text matches.

**Scope:** enrich candidates with catalogue metadata and one hop of confirmed graph context, within the token budget and subject to entitlement. This is what lets a calculation question reach both the methodology and its parameter schedule; measured on the benchmark's calculation and multi-hop questions. It also adds confirmed graph matches (concept names and aliases, subject to entitlement) to the answerability coverage signal, so a question that uses a codename or synonym isn't reported as unsupported.

### add-answerability-check

- **Status:** in-progress
- **Size:** M
- **Capabilities:** retrieval-pipeline, mcp-server
- **Depends on:** add-benchmark-harness, improve-retrieval-basics
- **Source:** auto-ontology evaluation (2026-11-27)
- **Owner:** `emphilip`

**Problem:** retrieval always returns its best fragments, even when nothing in the catalogue covers the question, so agents answer from weak context instead of saying they can't.

**Scope:** a coverage signal on `retrieve_for_context` (and possibly a separate `check_answerable` tool) that reports which parts of the question have support and how strong it is. The signal comes from retrieval scores and the question's terms in the returned fragments, with no extra model call by default. Graph matches join it in `add-graph-enriched-retrieval`: concept aliases merge across documents of every classification, so they wait for `add-graph-entitlement`. Measured on the benchmark's unanswerable questions: the target is at least 90% abstention, with no drop in accuracy on answerable ones.

### add-supersession-aware-retrieval

- **Status:** in-progress
- **Size:** S
- **Capabilities:** retrieval-pipeline, ingestion, mcp-server
- **Depends on:** add-benchmark-harness, improve-retrieval-basics
- **Source:** benchmark programme (2026-12-01)
- **Owner:** `emphilip`

**Problem:** when a document is replaced by a newer version, both compete in retrieval, so an agent can quote a superseded value (for example an old fee) next to the current one.

**Scope:** honour the `supersedes` and `superseded_by` links that documents declare in their front matter: leave superseded versions out by default (or rank them below their replacement when asked for history), and say which version answered. Extracted knowledge-graph `supersedes` edges are not used, because they join concepts, not document versions. Measured on the benchmark's supersession questions.

### add-public-benchmarks

- **Status:** in-progress
- **Size:** M
- **Capabilities:** benchmark
- **Depends on:** add-benchmark-harness
- **Source:** benchmark programme (2026-12-01)
- **Owner:** `emphilip`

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

- **Status:** in-progress
- **Size:** M
- **Capabilities:** mcp-server, retrieval-pipeline, entitlement-audit
- **Depends on:** add-answerability-check
- **Source:** auto-ontology evaluation (2026-11-27)
- **Owner:** `emphilip`

**Problem:** openCG covers documents and code; questions about numbers in databases need a text-to-SQL layer such as auto-ontology, and agents must pick the right server themselves.

**Scope:** configure an external MCP server for structured data. Return a routing hint, or forward the question, when coverage shows a data question. Identity is propagated; nothing is forwarded without configuration. Shown as a joint demo with auto-ontology, not a contest: SQL accuracy is its lane.

### redesign-admin-ui

- **Status:** in-progress
- **Size:** M
- **Capabilities:** admin-ui
- **Depends on:** add-identity-and-opa, upgrade-admin-ui-next-16
- **Source:** owner request (2026-12-02): "make sure the UI for the admin is modern, sleek, and intuitive to use"; Linear as the look-and-feel reference
- **Owner:** `emphilip`

**Problem:** the admin UI works but does not feel finished. Page titles are three different sizes (three pages render theirs as body text, and both detail pages have none), no page shows anything while it loads, a stopped pipeline looks like an empty catalogue, empty states point to `make` commands, and there is no keyboard path through the app. Colours are hard-coded in two separate palettes, so the themes drift. This sits in Now outside the benchmark programme: it neither blocks the programme nor waits for it, and the comparison demo is shown in this UI.

**Scope:** the first of five slices of the redesign:
- design tokens for both themes;
- a slim app shell with the openCG logo, a command palette and keyboard shortcuts;
- one page frame for every route (header, loading skeleton, error and not-found states);
- a compact mode banner and user menu;
- an offline help and status page;
- small label, target-size and overflow fixes on the other pages;
- accessibility (WCAG 2.2 AA), layout-stability and responsive checks in e2e and Storybook.

Page bodies keep their layout until the follow-up slices; the overview only gets the page header and a loading skeleton. Accessibility exceptions for those bodies may sit in a checked-in list that the follow-ups empty.

### redesign-admin-overview

- **Status:** ready
- **Size:** M
- **Capabilities:** admin-ui
- **Depends on:** redesign-admin-ui
- **Source:** redesign-admin-ui review (2026-12-02)

**Problem:** the overview misleads and doesn't help a newcomer. "Recent queries" is the length of a 100-row page, so it never passes 100, and "Top sources" counts only the first 200 entities. Every read turns a failed service into an empty list, so a stopped ingestion service shows zero connectors, not an error. On an empty stack the page is four zeros, and its empty state points to `make ingest-git` instead of the Run-now form.

**Scope:** rebuild `/` on the `redesign-admin-ui` frame, from existing pipeline read endpoints only:
- a fixed card grid that doesn't shift as cards load;
- status-reporting reads that are shared per request and keep sign-in and permission redirects;
- honest labels and card links;
- recent queries and recent ingestion runs panels;
- per-card loading and error states, with an `ErrorState` card variant;
- a getting-started checklist that tracks real data: ingest a repository, then connect an AI tool and ask it a question.

It modifies the `admin-ui` requirement "Overview dashboard at /", and removes `/` and `BreakdownCard`'s story entries (Tremor's chart legend markup) from the accessibility exceptions list.

### redesign-admin-data-pages

- **Status:** in-progress
- **Size:** M
- **Capabilities:** admin-ui, retrieval-pipeline, catalog-store
- **Depends on:** redesign-admin-ui
- **Source:** redesign-admin-ui (2026-12-02); admin UI usability audit (2026-12-10)
- **Owner:** `emphilip`

**Problem:** the entity, query and ingestion lists use fixed-pixel grid columns that crush or overflow on narrow screens (a query row is 709 px wide on a 390 px phone), the query list has no column headers or dates, filters are bare inputs, the entity tombstone uses the browser's `confirm()`, and recent ingestion runs only update on reload. A pipeline that answers with an error still shows "No entities match", and tombstoned entities carry a bare "RIP" badge. A query's detail page lists its context as raw entity IDs with no titles or links, under labels such as `final_context_hash`. The query list stops at the newest 100 rows with no paging or search, and the entity list has no title search.

**Scope:** `/entities`, `/entities/[id]`, `/queries`, `/queries/[id]` and `/ingestion` on the new design system: one data table component (headers, responsive columns, row keyboard navigation), URL-driven filter bars, empty states that tell "nothing here" from "could not load", confirmation dialogs instead of browser dialogs, a run-now dialog and live run status, and plain-language labels ("Tombstoned" instead of "RIP", with e2e updated). Each page registers its primary actions in the command palette and removes its routes from the accessibility exceptions list. From the usability audit:
- the query detail page shows its context as catalogue entities (title, source, classification, a link) and its candidates with their decisions, through a new entitlement-filtered `POST /entities/lookup`, where an entity the viewer may not see looks exactly like a missing one;
- `GET /audit/recent` gains a keyset cursor and filters (query text, user, outcome, correlation ID), with a trigram index on the query text, so `/queries` pages and searches;
- `GET /entities` gains a title search (`q`) on the existing title trigram index.
- at the owner's request (2026-12-10), entities show their description (list rows, the entity page and the query detail), the entity page shows front-matter document details and the graph concepts found in it (an entitled `source_entity_id` filter on `GET /graph/concepts`), clicking a concept opens the shared concept panel (built by whichever of this item and `redesign-admin-graph-and-vectors` lands first) with `?concept=<id>` and the scroll position kept, and a "Related documents" section stays hidden until `add-document-links` lands; the data comes from `add-entity-descriptions` and `add-graph-entitlement`.

The tombstone confirmation and the shared write helper come from `surface-admin-write-errors`, and full entity pages under entitlement from `fix-entitled-list-paging`; this item reuses both.

### redesign-admin-graph-and-vectors

- **Status:** ready
- **Size:** M
- **Capabilities:** admin-ui
- **Depends on:** redesign-admin-ui
- **Source:** redesign-admin-ui (2026-12-02)

**Problem:** the graph page's tabs are full-page links without tab semantics, the map canvas uses hard-coded colours and has no text alternative, merging concepts asks for comma-separated UUIDs in `window.prompt()`, and editing a relationship type uses another prompt. The vector page's results are hard to scan and its usage line shows raw field names such as `tokens_in`, and the graph's "candidate edges" go unexplained.

**Scope:** `/graph` and `/vectors` on the new design system: accessible tabs, a themed map with a keyboard-reachable list of the visible concepts, a concept picker for merge and a dialog for edit-type, a search-first vector page, and plain-language labels with short explanations for token usage and candidate relationships (with e2e updated). Each page registers its primary actions in the command palette and removes its routes from the accessibility exceptions list. The graph behaviour in the `admin-ui` spec stays as it is.

### add-permission-aware-admin-actions

- **Status:** ready
- **Size:** M
- **Capabilities:** admin-ui, identity-access, entitlement-audit
- **Depends on:** redesign-admin-ui, add-identity-and-opa
- **Source:** redesign-admin-ui (2026-12-02)

**Problem:** the admin UI cannot tell which actions the signed-in user may take, so a reader sees Tombstone, Promote, Run now and Add type and only learns on click, from a 403. Mirroring the role table in the UI would drift from the OPA policy.

**Scope:** a pipeline route that returns the actions the caller is allowed, decided by OPA (with a `ROUTE_ACTIONS` entry and tests). The admin UI disables the actions a user can't take, with the reason and the role that allows it, in pages and the command palette, and shows "Your access" in the user menu. The pipeline stays the authority: a 403 is still handled. Applies to whichever pages have been redesigned when it lands.

### restrict-dynamic-client-registration

- **Status:** in-progress
- **Size:** S
- **Capabilities:** identity-access
- **Depends on:** add-identity-and-opa
- **Source:** add-identity-and-opa task 15.9
- **Owner:** `emphilip`

**Problem:** the bundled Keycloak allows anonymous dynamic client registration in every environment, so anyone who can reach it can register an OAuth client.

**Scope:** turn anonymous registration off in staging and production, or cap it with trusted hosts and a client limit. Document how operators register MCP clients instead.

### isolate-service-env

- **Status:** in-progress
- **Size:** M
- **Capabilities:** identity-access
- **Depends on:** split-keycloak-env
- **Source:** split-keycloak-env review (2026-12-02)
- **Owner:** `emphilip`

**Problem:** compose gives the pipeline, ingestion, MCP server and admin UI the whole shared `.env` through `env_file`, so each container holds every secret in it, including ones it never uses. For example, the admin UI's OIDC client secret reaches the pipeline, ingestion and MCP server, and the Ollama Cloud key reaches every service.

**Scope:** replace the shared `env_file` with an explicit `environment:` list per service, so each container gets only the settings it reads. Add a check that fails when a service is given a setting it doesn't use, or misses one it needs. Extend smoke's container-environment check to every service. Update `.env.example` comments, OPERATIONS and the agent guides' compose convention.

### isolate-smoke-fixtures

- **Status:** in-progress
- **Size:** M
- **Capabilities:** smoke-testing
- **Depends on:** none
- **Source:** add-identity-and-opa verification (2026-11-23)
- **Owner:** `emphilip`

**Problem:** leftover smoke fixtures with identical text can push the current run's documents out of the top results, so smoke fails intermittently on long-lived stacks.

**Scope:** use run-unique query text and content, and clean up fixtures from earlier runs at the start of a run.

### fix-legal-fixture-prune

- **Status:** in-progress
- **Size:** S
- **Capabilities:** smoke-testing, identity-access
- **Depends on:** isolate-smoke-fixtures, add-graph-entitlement
- **Source:** local deployment of `development` (2026-12-12); owner decision the same day
- **Owner:** `emphilip`

**Problem:** the fixture prune that smoke and e2e run first tombstones earlier copies' graph items through the API as `opencg-smoke`, an admin without the `legal` role. Since `add-graph-entitlement`, a concept or edge that only the `confidential:legal` copy supports answers that identity with the missing-item `404`, so the prune stops and so does the run. Any stack that has run e2e once can't run it again, and CI's stack job, which runs smoke then e2e on one stack, fails.

**Scope:** a dedicated `opencg-smoke-prune` service account (`admin`, `reader`, `legal`) that the prune uses, optional so older `.env.keycloak` files and realms keep working; and, for a graph item the API still answers `404`, a direct tombstone through the pipeline's graph store that writes the same state change and audit row.

### add-entity-descriptions

- **Status:** in-progress
- **Size:** M
- **Capabilities:** ingestion, catalog-store, retrieval-pipeline, admin-ui
- **Depends on:** none
- **Source:** owner request (2026-12-10)
- **Owner:** `emphilip`

**Problem:** an entity shows only its title, source and classification, so nobody browsing the catalogue can tell what a document is about or how it relates to its neighbours without opening its body. Corpus documents carry a one-line `summary`, a type and an owner in their YAML front matter, but ingestion stores the front matter as raw text and reads only the title from it.

**Scope:** a short, deterministic `description` on every entity, written at ingest with no model call: the front-matter `summary` or `description`, else the first prose paragraph, else a code file's docstring or leading comment, clipped at a sentence. A whitelisted, size-capped set of front-matter keys stored in `metadata`, and the front-matter owner in the existing `owner` column. A new idempotent init script, a one-off backfill from stored bodies with no re-ingest, the fields on `GET /entities` and `GET /entities/{id}` under the entity's own entitlement, and one line of description in today's entity list and detail page. Admins can edit a description, or reset it to the derived text, on the entity page and in the concept panel; edits survive re-ingest and are logged. Retrieval, embeddings, fragments and MCP tools are unchanged.

### add-document-understanding

- **Status:** in-progress
- **Size:** M
- **Capabilities:** ingestion, catalog-store, retrieval-pipeline, admin-ui
- **Depends on:** add-entity-descriptions
- **Source:** owner request (2026-12-11)
- **Owner:** `emphilip`

**Problem:** not every document carries a summary, and an author's summary says what they meant to write, not what openCG took from the document. Nobody can tell whether openCG has understood a document, or which documents are hard to understand.

**Scope:** a model-written "understanding" of at most 100 words on every live document, generated at ingest and by a resumable backfill, regenerated only when the document, model or prompt changes, best-effort and token-accounted. Users who can see a document rate its understanding from 1 to 5; the ratings, kept append-only, give the document a stored quality score. The fields on the entity API, the entity list, the entity page and the concept panel. No ranking by quality; no retrieval, embedding, fragment or MCP change.

### run-live-stack-checks

- **Status:** ready
- **Size:** S
- **Capabilities:** identity-access, retrieval-pipeline, showcase-packs, demo-corpus, benchmark
- **Depends on:** none
- **Source:** carried from the archived changes' unticked verification tasks (2026-12-08)

**Problem:** three changes shipped and were archived with checks still owed: runs against a live stack, two paid benchmark runs and an owner walkthrough that needs an interactive sign-in. No code is missing for any of them, but nobody has run them, and the archived task lists no longer track them.

**Scope:** run each check below, record its result in the pull request that closes this item, and fix or add a roadmap item for anything that fails. The `improve-retrieval-basics` checks (8.1–8.4) need `add-benchmark-harness`'s published baseline and reference row, and the corpus version it pins; the `split-keycloak-env` checks and the demo walkthrough can run now.
- `split-keycloak-env` 6.2: on a fresh clone, run `cp .env.example .env` and nothing else, then `make up-d` (`none` mode, no `.env.keycloak`), `make smoke`, `make e2e`, `make demo-up` and `make demo-smoke`. All pass in `oidc` mode, including smoke's container-environment checks.
- `split-keycloak-env` 6.3: on a stack seeded with `make demo-seed CORPUS=juniper-bay`, `make demo-corpus-smoke` passes and `demo/scripts/client-token.sh` still prints only the token.
- `split-keycloak-env` 6.4: with no `.env.keycloak`, `OPENCG_TEST_AUTH_MODE=none make e2e` passes and its restore succeeds.
- `split-keycloak-env` 6.5: in a checkout whose `.env` came from the old `.env.example`, `make up-d` stops and lists the nine Keycloak lines. After you delete them (`none` mode) it starts. After `scripts/keycloak-env.sh --move` (bundled Keycloak, `OPENCG__AUTH__MODE=oidc`), Keycloak comes back with its realm and data.
- `split-keycloak-env` 6.6: with `OPENCG__ENVIRONMENT=production` and a moved variable such as `OPENCG__KEYCLOAK__ADMIN_PASSWORD` injected into the pipeline container, the pipeline refuses to start with the migration message, which names the variable and not its value.
- `split-keycloak-env` 6.7: on a running `none`-mode stack, record the Postgres volume name and one catalogue row the check didn't create. Set `OPENCG__AUTH__MODE=oidc` and run `make up-d`, which recreates Postgres once. The volume and the row survive, and the pipeline and ingestion serve requests again without their own restart; if they don't, the preflight must restart them.
- `improve-retrieval-basics` 8.1 and 9.9: on a demo stack built from `main`, with every `retrieval.basics` switch on, re-seed with the corpus version the baseline pins (`make demo-seed CORPUS=juniper-bay@<version>`). Confirm `profile_mismatch` is 0 (see `docs/OPERATIONS.md`) and `make demo-corpus-smoke` reports no leaks. Record its coverage beside 92.5% (before the change) and 95.9% (v1.0.0, 2026-12-07).
- `improve-retrieval-basics` 8.2: a development-slice ablation, `make bench ARMS=A3 MODELS=gemma RUNS=1 SLICE=dev` once per row. The rows are all switches on (twice, for noise), each of `LEXICAL_CHUNKS_ONLY`, `ENGLISH_FTS`, `QUERY_PREFIX`, `DOCUMENT_PROFILE` and `ENTITLE_BACKFILL` off in turn, and the reference build. The services read the switches only from `.env`, so for each switch row set `OPENCG__RETRIEVAL__BASICS__<SWITCH>=false` in `.env` and run `make demo-up` to recreate the pipeline and ingestion before the bench command; a variable on the bench command line changes nothing. For `DOCUMENT_PROFILE`, also re-seed with `make demo-seed CORPUS=juniper-bay@<version>` before the row and again after you turn it back on. The reference build row is the same bench command on a stack built from the baseline's commit. Turn off any switch whose row leaks, or whose first-call recall@5 falls by more than the two all-on runs differ, and record why.
- `improve-retrieval-basics` 8.3: the evaluation-set keep decision on gemma4:31b, three runs: `make bench ARMS=A4-improve-retrieval-basics SLICE=eval`, then `make bench-report RUN=<run-id> BASELINE=<reference-run-id> KEEP=A4-improve-retrieval-basics`. The target is entitled accuracy. Record the scorecard and the ledger entry. The task also named a second model; since the owner's decision of 2026-12-07 only gemma4:31b keeps a change, and the frontier model is `add-frontier-model-benchmark`.
- `improve-retrieval-basics` 8.4 and 10.3: if the change is not kept, stop and bring the scorecard to the owner before any other retrieval change. If it is kept, add a roadmap item for the clean-up that removes the `retrieval.basics` switches.
- `add-showcase-seed-packs` 5.3, which also covers `add-identity-and-opa` 13.3: the owner follows `docs/DEMO.md` end to end on a fresh clone, connecting Claude Code over OAuth as `demo-reader` and as `demo-payments-ops`, and Cursor with a persona API key (`DEMO_API_KEYS=1`).

### fix-entitled-list-paging

- **Status:** in-progress
- **Size:** M
- **Capabilities:** catalog-store, entitlement-audit, vector-index, retrieval-pipeline, admin-ui
- **Depends on:** none
- **Source:** admin UI usability audit (2026-12-10)
- **Owner:** `emphilip`

**Problem:** `GET /entities` and `POST /search/vector` fetch a page and then drop the rows the caller may not see. When the newest 50 entities are all confidential, a reader's first page is empty while it reports thousands of matches (the local stack showed "7585 matching · showing 0"). Totals still count hidden rows on other pages, a search for 20 hits returns 8, and the overview's "Top sources" is built from the same short page.

**Scope:** return full pages of visible rows and totals that count only visible rows, for the entity list, vector search and the overview's source counts. Prefer pushing the caller's entitled classifications into SQL and the Qdrant filter, from one OPA decision per request, as `add-graph-entitlement` does for the graph; otherwise over-fetch until the page fills. No signal that anything was withheld. Tests for an all-hidden first page, totals and a short search.

### surface-admin-write-errors

- **Status:** in-progress
- **Size:** S
- **Capabilities:** admin-ui
- **Depends on:** none
- **Source:** admin UI usability audit (2026-12-10)
- **Owner:** `emphilip`

**Problem:** the graph and vocabulary write controls treat any response other than 401 or 403 as success (`checkProxyAuth` in `src/lib/proxy-client.ts`), so a 409, 422, 500 or 503 on promote, demote, delete, merge or deprecate clears the busy state and refreshes the page with no error. Destructive actions (delete, tombstone, deprecate) run without confirmation, and merge asks for concept IDs in a browser prompt.

**Scope:** a shared write helper that checks `res.ok`, shows the pipeline's error message (and a policy-outage message for 503 `policy_unavailable`), and toasts success; confirmation dialogs for destructive actions. The merge concept picker stays with `redesign-admin-graph-and-vectors`, which #19 adds. Vitest for each status, and an e2e test that a failed promote shows an error.

### fix-chat-fallback-model

- **Status:** in-progress
- **Size:** S
- **Capabilities:** model-providers
- **Depends on:** none
- **Source:** owner decision (2026-12-11), after a retired chat model silently stopped graph extraction
- **Owner:** `emphilip`

**Problem:** when the configured chat model no longer exists, every ingest-time chat call fails quietly: extraction and document understandings are skipped and only a counter moves. The legacy fallback for configs without a `providers.chat` block also names `gemma3:4b`, a model the stack never installs.

**Scope:** make an unavailable chat model loud (one error log naming the model and the setting, a `model_unavailable` error reason, and a warning on ingestion's `/readyz`), and replace the legacy fallback with chat features switched off plus a start-up warning.

## Next

### add-answer-sandbox

- **Status:** in-progress
- **Size:** M
- **Capabilities:** new: answer-sandbox, admin-ui, model-providers
- **Depends on:** none
- **Source:** owner request (2026-12-10)
- **Owner:** `emphilip`

**Problem:** openCG builds the context window an AI tool answers from, but nobody can watch that happen inside openCG. To see what an agent would be told, an operator wires up an MCP client and then reads raw entity IDs in the audit record, with no view of which fragments the model used or how it reached its answer.

**Scope:** an "Ask" page in the admin UI where a signed-in user chats with the configured chat model, which calls the MCP server's implemented tools in the pipeline as that user. A streamed trace shows the model's turns and tool calls, its reasoning text when the provider returns one, the exact context window with token counts, the answer with each citation tied to a fragment, and the fragments' sources with links to their entities and audit records. Rate limits, a `sandbox.chat` action and token accounting; no stored transcripts and no impersonation.

### add-preregistered-mcp-clients

- **Status:** ready
- **Size:** S
- **Capabilities:** identity-access
- **Depends on:** restrict-dynamic-client-registration
- **Source:** restrict-dynamic-client-registration review (2026-12-02)

**Problem:** outside `dev` and `test` the bundled Keycloak refuses anonymous client registration, so every operator creates MCP clients by hand. claude.ai can't register itself even in `dev`, because its callback isn't a local address, and some MCP clients can't be given a client ID at all.

**Scope:** ship pre-registered MCP clients in the committed realm, off by default: a public client for local tools (Claude Code, Cursor) and a confidential one for claude.ai and Claude Desktop's connectors, with standard flow only, PKCE `S256` and full scope off. An operator turns one on and sets its redirect URIs and, for claude.ai, its secret. Document which MCP clients can use them, and update the manual steps in OPERATIONS and MCP.

### add-mcp-connect-page

- **Status:** in-progress
- **Size:** M
- **Capabilities:** admin-ui
- **Depends on:** redesign-admin-ui, restrict-dynamic-client-registration
- **Source:** owner request (2026-12-13)
- **Owner:** `emphilip`

**Problem:** connecting an AI tool is the first thing a new user does, and the admin UI covers it in one short section of `/help`: three clients, the URL, no client-ID steps and nothing for claude.ai or VS Code. The full steps live in `docs/MCP.md`, which the admin UI can't serve (it may run air-gapped), and the user has to work out which of its variants fits their deployment's sign-in mode, environment and address.

**Scope:** a `/connect` page in the admin UI with per-client instructions for Claude Code, Claude Desktop, Cursor, VS Code, claude.ai, ChatGPT and other MCP clients, each with this deployment's MCP URL filled in and a copy button, and a one-click install button wherever the client has an install link (claude.ai, VS Code, Cursor; ChatGPT has none, so its button opens its plugins page with the values ready to paste). The steps follow the deployment's sign-in mode and environment: open-mode warnings and dev API keys, OAuth sign-in steps, and client-ID variants filled in from fields that never leave the browser. claude.ai is flagged when the address isn't public HTTPS. The page is reached from the sidebar, the palette, a `G` then `C` shortcut and `/help`, whose connect section shrinks to the URL and a link. `docs/MCP.md` gains VS Code. No pipeline or MCP server change.

### add-connector-framework

- **Status:** in-progress
- **Size:** M
- **Capabilities:** ingestion, admin-ui
- **Depends on:** none
- **Source:** add-foundation 10.1, 10.7; split from add-confluence-connector
- **Owner:** `emphilip`

**Problem:** git is hard-wired as the only source, so every new connector would reinvent fetching, change detection, scheduling and status.

**Scope:** a connector interface (`discover`, `fetch`, `list_changes`, `chunk`, `metadata`), scheduled runs with retry and backoff, per-source classification (including a map from a source's own labels), connector status for `/connectors` and the admin UI, and the git connector moved onto it. What the later connectors all need from it: secrets read from the environment or files, an incremental sync cursor saved across restarts, audited tombstones for deletions a source reports, and a CLI command to run one configured source. Fixture-based tests every connector reuses.

### tombstone-deleted-git-files

- **Status:** in-progress
- **Size:** S
- **Capabilities:** ingestion, observability
- **Depends on:** none
- **Source:** add-foundation 10.2; PR #7 review (2026-11-30)
- **Owner:** `emphilip`

**Problem:** re-ingesting a git repository adds and updates documents but never tombstones those whose files were deleted or renamed, so retrieval keeps serving content that no longer exists in the source.

**Scope:** after a successful run, tombstone (audited, like any other) every live entity from that repository whose file is no longer in the tree, including the chunks under it, every chunk a still-present file no longer produces, and every file the run no longer yields (skipped as too large or not UTF-8, or newly ignored), deleting the vector points of tombstoned chunks; report the count in the run summary. Tests for delete, rename and an unchanged re-run.

### fix-concept-tombstone-consistency

- **Status:** ready
- **Size:** S
- **Capabilities:** knowledge-graph, ingestion
- **Depends on:** none
- **Source:** isolate-smoke-fixtures review (2026-12-02)

**Problem:** deleting (tombstoning) a concept leaves the knowledge graph inconsistent in two ways. When a code concept a reviewer tombstoned is re-ingested, the Graphifyy writer keeps it tombstoned in Postgres but marks it confirmed in the graph store, and re-confirms its edges. And a tombstoned concept's edges stay live, so the candidate review queue still lists them.

**Scope:**
- Re-ingest: decide whether re-ingesting brings a tombstoned code concept back or leaves it tombstoned, and make the Postgres row and the graph store agree either way, along with its edges.
- Concept tombstone: tombstone the concept's live edges with it (audited, like any other), or have the edge lists and traversal skip edges with a tombstoned endpoint.
- Tests for both, through the code and text writers and the review API.

### entitle-entity-tombstone

- **Status:** in-progress
- **Owner:** emphilip
- **Size:** S
- **Capabilities:** entitlement-audit, catalog-store
- **Depends on:** none
- **Source:** code review of `add-ossie-import` (PR #53, 2026-12-11)

**Problem:** `DELETE /entities/{id}` checks only the `entity.tombstone` action (admin). It never asks the entitlement policy whether the caller may read the entity, so an admin without the `legal` role can tombstone a `confidential:legal` document and read its title and classification in the response.

**Scope:** run the entity through the entitlement decision before tombstoning, answer 404 when it is denied (the same answer as a missing entity), audit the decision, and test it with an admin who lacks the classification's role.

### redact-trace-attributes

- **Status:** in-progress
- **Owner:** emphilip
- **Size:** S
- **Capabilities:** observability
- **Depends on:** none
- **Source:** code review of `add-log-aggregation` (PR #54, 2026-12-11)

**Problem:** FastAPI's automatic request spans record the full URL including its query string, and MCP server spans record upstream error messages, so search text and error bodies can reach Tempo. The baseline scenario that `pipeline.retrieve` is the root span is also out of date: FastAPI now opens a request span above it.

**Scope:** strip query strings and raw paths from request-span URLs (paths hold entity IDs and concept names; `http.route` stays) and keep error-message text out of span attributes (status and error type only), with tests that fail if a query or error body reaches a span. Correct the root-span scenario in the observability spec.

### upgrade-graphifyy

- **Status:** in-progress
- **Size:** S
- **Capabilities:** ingestion, knowledge-graph
- **Depends on:** none
- **Source:** Dependabot alert 109 (GHSA-pcc4-rvhr-2pr8), PR #22 (2026-12-09)
- **Owner:** `emphilip`

**Problem:** the pinned graphifyy (`>=0.8,<0.9`) has a Fortran-extractor flaw that lets an untrusted repository read and exfiltrate host files during `make ingest-git`. The fix, 0.9.70, can't be taken as a plain bump: 0.9 builds code-symbol IDs from the absolute path of the temporary checkout, so every re-ingest of the same repository would mint new IDs, adding duplicate chunk entities that keep being served (`test_extract_code_symbol_ids_are_stable` fails).

**Scope:** move to graphifyy `>=0.9.70`, and keep code-symbol IDs stable across checkouts by deriving them from the file's name, never the temporary checkout, keeping today's IDs. If 0.9 can't do that, normalise its IDs before they're stored. Confirm the upgrade blocks the advisory's host-file read with a test fixture repository. Update the `adopt-graphifyy` contract where 0.9's output differs. The stable-ID test and the smoke code-graph check must pass.

### add-provider-adapters

- **Status:** in-progress
- **Size:** M
- **Capabilities:** model-providers
- **Depends on:** add-rerank-and-compression
- **Source:** add-foundation 6.1, 6.4, 6.5, 6.7
- **Owner:** `emphilip`

**Problem:** only Ollama (local and Cloud) adapters exist.

**Scope:** provider protocols, a registry resolving `provider:model`, an OpenAI-compatible adapter with usage accounting, and recorded-response tests. The Anthropic adapter moved to `add-anthropic-adapter`, because the owner decided on 2026-12-07 not to use an Anthropic API key for now.

### add-audit-search

- **Status:** in-progress
- **Size:** S
- **Capabilities:** entitlement-audit, retrieval-pipeline
- **Depends on:** none
- **Source:** add-foundation 12.3, 12.5
- **Owner:** `emphilip`

**Problem:** the audit API offers only recent rows and lookup by ID. The `legal_hold` flag exists in the schema, but nothing can set it.

**Scope:** filter by correlation ID, principal, time, entity and tool, and add an admin action to set legal hold. API only: the admin query pages are being rebuilt by `redesign-admin-ui` and `redesign-admin-data-pages`, so they can call this API once they settle.

### filter-audit-reads-by-entitlement

- **Status:** ready
- **Size:** M
- **Capabilities:** entitlement-audit, retrieval-pipeline, admin-ui
- **Depends on:** add-audit-search
- **Source:** add-audit-search proposal review (2026-12-10); Open Questions 1 and 2 of the redesign-admin-data-pages proposal (PR #36), which this should follow

**Problem:** every retrieval audit read (`/audit/recent`, `/audit/{id}`, `/audit/search` and an entity's audit appearances) returns each row's query text and candidate and final entity IDs to anyone with `audit.read`, which readers hold. A query can echo what its retrieval returned, so a viewer learns about documents their roles don't cover.

**Scope:** one entitlement filter applied to every retrieval audit read: withhold the query when the retrieval returned an entity the viewer may not read, list only readable entity IDs and decisions, and show withheld values plainly in the admin UI. Decide with the owner whether readers keep `audit.read`.

### add-ossie-import

- **Status:** in-progress
- **Size:** M
- **Capabilities:** knowledge-graph, retrieval-pipeline, entitlement-audit
- **Depends on:** add-domain-ontology
- **Source:** auto-ontology evaluation (2026-11-27)
- **Owner:** `emphilip`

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

**Scope:** import and export Turtle with RDFLib, mapping SKOS concepts, labels and hierarchy, OWL classes as kinds and PROV-O as lineage. Import validates with pySHACL, previews the changes as a dry run, is idempotent by IRI and records itself as a lineage activity. Export writes confirmed kinds, concepts, links and lineage. It should follow `add-ossie-import`'s pattern: the imported document as a catalogue entity that every imported row cites, with `import` lineage and audit rows.

### add-ontology-admin-ui

- **Status:** ready
- **Size:** M
- **Capabilities:** admin-ui
- **Depends on:** add-domain-ontology
- **Source:** owner review of the graph screens (2026-12-08)

**Problem:** the graph pages show a force-directed map and a flat concept list, so the domain's vocabulary, its kinds and its lineage are invisible to the people who curate it.

**Scope:** a list-first concept browser grouped by kind; a concept page with definition, aliases, kind, broader and narrower concepts, links and its lineage trail; kind review (confirm, rename, merge); link editing; and, once `add-ontology-turtle-io` lands, Turtle upload with the dry-run preview. Storybook and e2e coverage.

### add-log-aggregation

- **Status:** in-progress
- **Size:** M
- **Capabilities:** observability, smoke-testing
- **Depends on:** none
- **Source:** add-observability-stack task 9.4a; add-foundation 13.1
- **Owner:** `emphilip`

**Problem:** traces and metrics are in the overlay, but logs are not, so there is no jump from a trace to its log lines.

**Scope:** structured JSON logs with `trace_id` and `correlation_id` from every service, Loki in the observability overlay, and trace-to-logs links in Grafana.

### add-intent-classifier

- **Status:** in-progress
- **Size:** M
- **Capabilities:** retrieval-pipeline, model-providers
- **Depends on:** add-provider-adapters, add-benchmark-harness
- **Source:** add-foundation 5.3
- **Owner:** `emphilip`

**Problem:** pipeline stage 2 is skipped, so every query gets the same retrieval plan.

**Scope:** classify intent through a provider adapter into a `RetrievalPlan` (sources, weights, graph depth), with skip rules, token accounting and the plan recorded in the audit row.

### add-custom-api-connector

- **Status:** in-progress
- **Size:** M
- **Capabilities:** ingestion, admin-ui
- **Depends on:** add-connector-framework
- **Source:** add-foundation 10.4
- **Owner:** `emphilip`

**Problem:** internal systems that expose JSON APIs can't be ingested.

**Scope:** a YAML-configured HTTP connector with JSONPath extraction and field mapping, built on the connector framework.

### add-web-indexer

- **Status:** in-progress
- **Size:** M
- **Capabilities:** ingestion, admin-ui
- **Depends on:** add-connector-framework
- **Source:** add-foundation 10.5

**Problem:** public and intranet web pages can't be ingested.

**Scope:** an allow-listed crawler that respects robots.txt and nofollow, resolves canonical URLs and skips binaries.

### add-background-enrichment

- **Status:** in-progress
- **Size:** L
- **Owner:** `emphilip`
- **Capabilities:** new: background-enrichment, ingestion, catalog-store, knowledge-graph
- **Depends on:** none
- **Source:** add-foundation 8.3, 11.1–11.4, 11.6

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

**Problem:** nothing happens after ingest: freshness is never updated and relationships are only extracted once.

**Scope:** a worker runtime on Valkey, a change-driven worker on ingest events, a freshness sweep that drives `freshness_state`, and scheduled relationship inference over recently changed documents. Inference across the whole graph is `add-global-relationship-inference`.

### add-usage-feedback

- **Status:** in-progress
- **Owner:** `emphilip`
- **Size:** M
- **Capabilities:** mcp-server, catalog-store, retrieval-pipeline, background-enrichment
- **Depends on:** add-background-enrichment
- **Source:** add-foundation 2.2 (usage signals), 4.6, 11.5

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

**Problem:** the `submit_feedback` MCP tool is advertised but returns "not implemented", so the system can't learn from use.

**Scope:** store feedback as usage signals, aggregate a usage score, and make it available to ranking. Document quality scores from `add-document-understanding` are one of the signals.

### add-audit-replay

- **Status:** in-progress
- **Size:** M
- **Capabilities:** entitlement-audit, retrieval-pipeline, vector-index
- **Depends on:** add-audit-search
- **Source:** add-foundation 5.10, 9.4, 12.4, 12.6
- **Owner:** `emphilip`

**Problem:** audit rows record what was returned, but a decision can't be reconstructed: `vector_snapshot_id` is always null and there is no replay.

**Scope:** record vector snapshots per request, and add a replay endpoint that rebuilds the context from stored versions and reports any divergence. The snapshot is a fingerprint of what the index returned plus the returned text, stored by hash, not a Qdrant collection snapshot. A replay as the original caller needs a policy decision, shows the replayer only text they may read, and is always audited.

### bind-audit-replay-provenance

- **Status:** in-progress
- **Size:** S
- **Capabilities:** entitlement-audit
- **Depends on:** add-audit-replay
- **Source:** audit replay implementation review
- **Owner:** `emphilip`

**Problem:** two sources can return identical text. If the replay text store also keeps the first title and source URI under that text hash, a replay can attribute a fragment to another source and disclose its metadata. Replacing a restricted fragment with a less restricted version can also make the historical copy visible under a check of the live entity alone.

**Scope:** retain fragment provenance and its entitlement inputs per retrieval. Use them alongside the live entitlement decision to guard replayed historical text and metadata. Keep the text deduplicated per tenant and its integrity checks intact. Land the two replay changes together.

### add-audit-partitions

- **Status:** in-progress
- **Owner:** `emphilip`
- **Size:** S
- **Capabilities:** entitlement-audit
- **Depends on:** none
- **Source:** add-foundation 2.2; README known issue

**Problem:** every audit row lands in the default partition.

**Scope:** pre-create weekly partitions on a schedule and document retention. Dropping a partition must keep rows under legal hold (`add-audit-search`). Retention must also keep the stored fragment text (`opencg.context_text`, `add-audit-replay`) that retained or held rows refer to.

### add-graph-communities

- **Status:** in-progress
- **Size:** M
- **Capabilities:** knowledge-graph, ingestion, admin-ui
- **Depends on:** add-graph-entitlement
- **Source:** add-foundation 7.5

**Problem:** the graph has no higher-level structure for browsing or summarising.

**Scope:** a scheduled community-detection job over confirmed edges, with stored assignments shown in the graph map, and optional, entitlement-safe model summaries.

### add-fibo-seed

- **Status:** ready
- **Size:** S
- **Capabilities:** knowledge-graph
- **Depends on:** add-ontology-turtle-io
- **Source:** open-source ontology landscape review (2026-12-08)

**Problem:** a bank starting with openCG has to wait for kinds to be induced from its own documents, when an open financial ontology already covers much of its vocabulary.

**Scope:** an optional seed of selected FIBO (Financial Industry Business Ontology, MIT licence) modules loaded through Turtle import, mapped onto induced kinds, and measured on the Juniper Bay corpus against induction alone.

### add-vector-projection

- **Status:** in-progress
- **Owner:** `emphilip`
- **Size:** M
- **Capabilities:** admin-ui, vector-index
- **Depends on:** none
- **Source:** add-foundation 14.4

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

**Problem:** vector neighbourhoods are shown only as ranked lists.

**Scope:** a 2D projection (for example UMAP) of a neighbourhood in `/vectors`, computed by a small sidecar.

### add-local-prod-profile

- **Status:** in-progress
- **Size:** M
- **Capabilities:** new: deployment
- **Depends on:** isolate-service-env, restrict-dynamic-client-registration
- **Source:** add-foundation 15.2, 15.3
- **Owner:** `emphilip`

**Problem:** compose has a single `dev` profile with built images and no hot reload, and there is no production-shaped local profile.

**Scope:** a source-mounted `dev` profile with hot reload, and a `local-prod` profile with built images, restricted ports and production guards on.

### add-helm-chart

- **Status:** in-progress
- **Size:** L
- **Capabilities:** deployment
- **Depends on:** add-local-prod-profile
- **Source:** auto-ontology evaluation (2026-11-27)

**Problem:** openCG runs only under Docker Compose.

**Scope:** a Helm chart for Kubernetes with external Postgres, Qdrant, Valkey, embeddings and OIDC, fail-safe production settings, secrets only by reference, and offline lint, template and kubeconform checks in CI, packaged as a CI artifact. Publishing to a registry is `publish-helm-chart`.

### publish-helm-chart

- **Status:** ready
- **Size:** M
- **Capabilities:** deployment
- **Depends on:** add-helm-chart
- **Source:** add-helm-chart design D1

**Problem:** the chart installs only from the repository, and no openCG image is published, so every operator builds and hosts their own images.

**Scope:** on a release tag, build and push the five openCG images and the chart to a registry the owner chooses, with provenance and signatures, one version for chart and images, and the chart's default image registry set to it.

### add-alerting

- **Status:** in-progress
- **Owner:** `emphilip`
- **Size:** M
- **Capabilities:** observability, smoke-testing
- **Depends on:** add-log-aggregation
- **Source:** add-observability-stack non-goals; README "Not in v0"

**Problem:** dashboards exist but nothing alerts on errors, latency or cost.

**Scope:** Prometheus alert rules, tested offline, in the overlay for provider errors, policy-unavailable responses, latency and daily cost, plus scrape-target-down and request-error alerts so a dead or failing service isn't silent, an unpriced-tokens alert because the cost alert is blind to tokens the price table can't price, and an always-firing watchdog that proves delivery; Alertmanager in the overlay with safe default receivers, shown in Grafana (Alertmanager receivers replace Grafana contact points so rules stay testable with `promtool`).

### add-observability-negative-checks

- **Status:** in-progress
- **Owner:** emphilip
- **Size:** S
- **Capabilities:** observability, smoke-testing
- **Depends on:** none
- **Source:** add-observability-stack task 7.3

**Problem:** the overlay smoke checks were never shown to fail on a broken config.

**Scope:** scripted runs that break the config deliberately (Tempo exporter removed, ingestion `/metrics` unmounted) and confirm smoke goes red, then green.

### add-durable-ingestion-runs

- **Status:** in-progress
- **Owner:** `emphilip`
- **Size:** S
- **Capabilities:** ingestion, admin-ui
- **Depends on:** add-connector-framework
- **Source:** `services/ingestion/src/opencg_ingestion/runs.py`; admin UI ingestion page

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

**Problem:** ingestion run history is kept in memory and lost on restart.

**Scope:** store runs in Postgres and show their history in `/ingestion`.

### add-multi-tenancy

- **Status:** ready
- **Size:** L
- **Capabilities:** identity-access, catalog-store, vector-index, entitlement-audit
- **Depends on:** add-graph-entitlement
- **Source:** README "Not in v0"

**Problem:** a tenant comes from the token, but data is not fully isolated per tenant across every store and route.

**Scope:** tenant isolation in Postgres, Qdrant and the graph on every route, tenant administration, and tests proving that no data crosses tenants.

### add-contributor-guides

- **Status:** in-progress
- **Size:** S
- **Capabilities:** new: documentation
- **Depends on:** add-connector-framework, add-provider-adapters
- **Source:** add-foundation 16.2–16.4, 16.6

**Problem:** the architecture page doesn't show the reference architecture, and there is no guide for adding a connector or a model provider.

**Scope:** the reference architecture diagram added to the existing `docs/ARCHITECTURE.md`, `docs/CONNECTORS.md` and `docs/MODEL_PROVIDERS.md`, each guide kept in step with its interface by a test.

## Later

### add-global-relationship-inference

- **Status:** ready
- **Size:** M
- **Capabilities:** background-enrichment, knowledge-graph
- **Depends on:** add-background-enrichment
- **Source:** add-foundation 11.4 (weekly global run); split from add-background-enrichment

**Problem:** relationship inference only looks inside one recently changed document, so relations between concepts that never share a document are never proposed.

**Scope:** a weekly worker schedule that picks candidate concept pairs across documents (shared neighbours or co-mention), asks the chat model for vocabulary relations with a token budget per run, and writes candidate edges with evidence, measured for review load before it is turned on by default.

### add-sharepoint-connector

- **Status:** ready
- **Size:** M
- **Capabilities:** ingestion
- **Depends on:** add-connector-framework
- **Source:** roadmap review (2026-11-27): banks and wealth firms mostly keep documents in SharePoint and Microsoft 365

**Problem:** the most common document store in financial services can't be ingested.

**Scope:** a SharePoint Online connector on the framework using Microsoft Graph with app-only auth: incremental sync by delta query, Office and PDF text extraction, and classification per site or library, optionally mapped from sensitivity labels.

### add-confluence-connector

- **Status:** ready
- **Size:** M
- **Capabilities:** ingestion
- **Depends on:** add-connector-framework
- **Source:** add-foundation 10.3; deferred reason in `services/ingestion`

**Problem:** teams that keep their knowledge in Confluence can't ingest it.

**Scope:** a Confluence connector on the framework: incremental sync, storage-format-to-text conversion with the storage format kept in metadata, and classification per space.

### add-frontier-model-benchmark

- **Status:** ready
- **Size:** M
- **Capabilities:** benchmark
- **Depends on:** add-benchmark-harness
- **Source:** owner decision (2026-12-07)

**Problem:** the benchmark runs on gemma4:31b only, so it shows openCG against closed book, long context and plain RAG on one open model, but not whether openCG beats a frontier model used alone, the comparison the Now programme says follows.

**Scope:** add a frontier model (Claude Opus 5.5 or its successor) as a second answering model, reached through Amazon Bedrock, Google Vertex AI or a direct API key, with no refusal fallbacks. Run arms A0–A3 on it as its own pre-registered extension: its hypotheses, Holm family and keep-rule margins recomputed for two models, reviewed by a statistician before they land on `main`, its own cost gate and budget approval, and its own baseline scorecard beside the gemma one. Decide whether later keep decisions must then hold on both models.

### add-anthropic-adapter

- **Status:** ready
- **Size:** S
- **Capabilities:** model-providers
- **Depends on:** add-provider-adapters
- **Source:** add-foundation 6.3; split from add-provider-adapters (2026-12-10)

**Problem:** chat can use Ollama or any OpenAI-compatible server, but not Anthropic's Messages API directly.

**Scope:** an Anthropic adapter for the chat capability on the provider registry, with `usage.input_tokens` and `usage.output_tokens` accounting, price rows with `source` and `as_of`, and recorded-response tests. Start it only once the owner decides to use an Anthropic API key.
