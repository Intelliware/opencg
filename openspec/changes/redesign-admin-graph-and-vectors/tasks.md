## 1. Roadmap and sequencing

- [x] 1.1 Set `redesign-admin-graph-and-vectors` in `ROADMAP.md` to `proposed` with Owner `emphilip`; extend its Scope with the audit findings in proposal.md's "Scope changes", its Capabilities with `knowledge-graph` and `vector-index`, and its `Depends on` with `add-graph-entitlement`. Verify with `make check-roadmap` and `openspec validate redesign-admin-graph-and-vectors --strict`
- [x] 1.2 On the owner's approval, set the item to `in-progress` and record the answers to the Open Questions in design.md. Verify with `make check-roadmap` Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.
- [ ] 1.3 Confirm `redesign-admin-ui` (#19) is merged, and rebase this branch on `main`. Verify that `openspec list` no longer shows `redesign-admin-ui` as in flight or that its archive is scheduled before this change's
- [ ] 1.4 Confirm `add-graph-entitlement` (#25) and `surface-admin-write-errors` (#32) are merged (design D1), and add `surface-admin-write-errors` to the item's `Depends on`. Verify with `make check-roadmap`
- [ ] 1.5 If `add-ontology-admin-ui` (#26) has landed, move its "Open concept page" link from `ConceptDetail` to `ConceptPanel`'s Open full page, and rebase its `ConceptRow` link into the rewritten row. Verify its e2e still passes

## 2. Graph tabs, paging and concept URLs (admin UI)

- [ ] 2.1 Add `GraphTabs` (Radix Tabs, `activationMode="manual"`, URL-driven, labels Map, Concepts, Candidates, Vocabulary) with stories for each tab and the pending state, and use it in `graph/page.tsx` and `graph/loading.tsx` (design D2). Verify with a vitest for arrow, Home, End and Enter, and that the tab list fits at 360 px in Storybook
- [ ] 2.2 Add `ListPager` with stories (first, middle, last, past the end) and wire `?page=` into the Concepts and Candidates tabs, sending `offset` and reading `has_more` (design D8). Verify with vitest on the offsets and disabled states
- [ ] 2.3 Make Concepts rows open `ConceptPanel` (phase 4a), and make `/graph?concept_id=<id>`, with or without `tab=concepts`, render the Concepts list with the panel open and rewrite the URL to `tab=concepts&concept=<id>` (design D8). Verify with vitest on both URLs
- [ ] 2.4 Add "Browse concepts", "Review candidate relationships" and "Manage relationship types" to `src/lib/commands.ts` and the registry test (design D13). Verify with `pnpm --filter @opencg/admin-ui test`

## 3. Graph API: names, descriptions, evidence and facets (pipeline, shared)

- [ ] 3.1 In `storage/graph.py`, add the concepts' projected names and descriptions to `list_edges` items from `add-graph-entitlement`'s projection, and `evidence` (`entity_id`, `title`, `source_uri`, `document_id`, `document_title`, `heading_path`, `span`) to edge items and neighbours, for the entitled, current evidence rows only (design D5, D17). Verify with fake `_Pool` / `_Conn` tests that record the SQL and arguments Done for `Neighbour` (the concept panel); edge list items come with 4b.1.
- [ ] 3.2 Add pipeline tests on #25's `confidential:legal` fixture: a reader without `legal` gets projected names and descriptions, only public evidence and no confidential span or count; a caller with `legal` gets both. Verify with `uv run pytest services/pipeline`
- [ ] 3.3 Add `document_id`, `extractor_version`, `sort` (`document`, `confidence`, `newest`, `type`) and `include=facets` (counts by type, document and extractor; confidence minimum and maximum) to `GET /graph/edges`, over #25's visible window (design D18). Verify with fake `_Pool` / `_Conn` tests for each parameter and a facets test where hidden edges aren't counted
- [ ] 3.4 Add the fields to `RelationshipEdge` list items and `Neighbour` in `packages/shared` and the Python mirrors, and document them in `docs/API.md`. Verify with `pnpm -r typecheck` Done for `Neighbour` and `ConceptDetail.sources`; edge list items come with 4b.1.
- [x] 3.5 Add `sources` (`entity_id`, `title`, `document_id`, `document_title`) to `GET /graph/concepts/{id}` from #25's entitled current concept sources, most recent first, with the shared type and `docs/API.md` (design D24). Verify with a fake `_Pool` / `_Conn` test and a `confidential:legal` fixture test that a reader sees only public sources
- [ ] 3.6 Check whether re-extraction revives a candidate tombstoned by Reject, and record the answer in design.md's risks (design D21). Verify with an ingestion unit test that pins today's behaviour

## 4. Map and concepts (admin UI)

- [ ] 4.1 Pick the default focus on the server from `GET /graph/edges` (confirmed, then candidate with candidates on and a note, then a list-first empty state) (design D3). Verify with vitest for each of the four cases
- [ ] 4.2 Add `MapConceptList` and `MapLegend` with stories, the canvas's `role="img"` label, and the "Show candidate relationships" switch (design D4). Verify with a vitest that activating a list row focuses the concept as a node click does
- [ ] 4.3 Add `ConceptPicker` and `EditTypeDialog` with stories, replacing both `window.prompt()` calls and using `surface-admin-write-errors`' helper (design D7); add a vitest that fails if `prompt(` appears in `src/`. Verify with `pnpm --filter @opencg/admin-ui test` `ConceptPicker` is in (the panel's Merge into…); `EditTypeDialog` and the `prompt(` check remain.

## 4a. Concept panel (admin UI)

- [x] 4a.1 If #36 or #26 has already added `ConceptPanel`, rebase onto it and extend it here instead of adding a second one (design D24). Verify that `src/components/` has one `ConceptPanel`
- [x] 4a.2 Add `ConceptPanel` on `ui/sheet.tsx` (`side="right"`, `max-w-md` from 768 px over a transparent overlay, full width over a dimmed one below), after Tailwind Plus's "File details example" layout or built from scratch, as the owner decides (Open Question 9). Include header, sections, sources, relationships as sentences, and a sticky footer. Add `EvidenceQuote` here with stories (span, no span, long span, several sources), for both the panel and candidate rows (design D17). Add stories: loading, full, candidate concept, no relationships, unavailable, policy outage, editing and phone. Verify with `make storybook-a11y`
- [x] 4a.3 Add the URL state: `concept=<id>` with `pushState` on open, `replaceState` and an in-panel stack of 10 on swap, `history.back()` or `replaceState` on close (design D24). Verify with vitest on open, swap, panel Back, browser Back, close and a directly opened link
- [x] 4a.4 Add the states: skeleton, "Concept not available" with no name for a 404, policy-outage and generic errors with Retry. Verify with vitest for 404, 503 `policy_unavailable` and 500
- [x] 4a.5 Add the footer actions through `adminWrite()`, with `ConfirmDialog` for Tombstone, the in-panel Edit form, Merge into…, Open in map, and Open full page only when #26's page exists. Verify with vitest on each request and on the hidden Open full page
- [ ] 4a.6 Open the panel from map nodes, `MapConceptList` (with refocus), Concepts rows, both names in candidate sentences and relationship names inside the panel; remove the map's inline detail column and retire `ConceptDetail.tsx`. Verify with vitest that each trigger sets `concept=` and that focus returns to the trigger on close Done for map nodes, the map's search, Concepts rows and relationship names, and `ConceptDetail.tsx` is retired; `MapConceptList` comes with 4.2 and candidate names with 4b.1.

## 4b. Candidate review (admin UI)

- [ ] 4b.1 Rewrite `CandidateEdgeRow` as a sentence with `src/lib/relationship-phrases.ts`, the vocabulary description, both concept descriptions and a stacked layout below 768 px; add the tab's explanation (design D16). Update its stories with a 390 px viewport. Verify with vitest that no UUID renders and in Storybook that no row overflows at 360 px
- [ ] 4b.2 Use `EvidenceQuote` (from 4a.2) in the candidate rows (design D17). Verify with vitest for span, no span and several sources
- [ ] 4b.3 Add `CandidateGroup` and `CandidateFilters` with stories; group by document, read facets, and put `type`, `document`, `extractor`, `sort` and `page` in the URL (design D18). Verify with vitest on grouping, "continued" headings and URL round-trips
- [ ] 4b.4 Add `ConfidenceBar` with stories, hidden with an explanation when the facets' minimum equals the maximum (design D19). Verify with vitest for both cases
- [ ] 4b.5 Add row selection (checkbox, Shift-click, Shift+X, "Select all" per group) and `BulkActionBar` with stories, sending per-edge calls through `adminWrite()` at most four at a time, one `ConfirmDialog` for bulk Reject, and a summary toast (design D20). Verify with vitest: concurrency cap, "12 promoted, 1 failed", and failed rows staying selected
- [ ] 4b.6 Make Promote primary and Reject (tombstone with the review reason, after confirmation) secondary; move Edit type, Open in map and Copy IDs into "More actions"; remove Demote and Delete from candidate rows (design D21). Verify with vitest on the request sent
- [ ] 4b.7 Add J, K, P, R, X and Shift+X to `src/lib/shortcuts.ts` under "Candidate review", scoped to `[data-candidate-review]`, with a roving tab index on rows (design D22). Verify with vitest that they don't fire in fields or when single-key shortcuts are off, and that the shortcuts dialog and `/help` list them
- [ ] 4b.8 Add the "Nothing to review" state with a link to the map and "Clear filters" (design D23). Verify with vitest

## 5. Vector search (pipeline, shared, admin UI)

- [x] 5.1 Return `parent_entity_id` and `chunk_index` on each `POST /search/vector` hit from the Qdrant payload, with `VectorSearchHit` updated in `packages/shared`, the Python mirror and `docs/API.md` (design D10). Verify with a pipeline test that hits, order and count are unchanged (Done: `_hit_fields` reads both, so projection points inherit them; `test_vector_search_hits_name_their_document` checks ids, order, scores and the null cases; the smoke script checks the run's hits carry both.)
- [x] 5.2 Make the form navigate to `/vectors?q=…&k=…`, run every search on the server page, and remove the client search path (design D9). Verify with `vectors/page.test.tsx` cases for `k` defaults and clamping and the origin guard (Done: `vectorSearchHref` and `clampTopK` in `src/lib/search.ts`; `page.test.tsx` covers default 10, clamping to 1–100, unreadable and repeated `k`, and the existing origin cases. The `/api/proxy/search/vector` route stays for `auth.spec.ts` and `add-vector-projection`.)
- [x] 5.3 Add `VectorResultGroup` with stories (one passage, several) grouping by `parent_entity_id`, with entity links and the count line (design D10). Verify with vitest on grouping order and counts (Done: `VectorResultGroup.test.tsx` uses the spec's ten-hit example, "10 passages from 8 documents"; stories pass `make storybook-a11y`.)
- [x] 5.4 Rename "show neighbours" to "More like this" as a URL navigation (design D11), and add `SearchUsage` with stories (priced, unpriced) replacing the raw usage labels (design D12). Verify with vitest that no `tokens_in` text renders (Done: "More like this" is a `next/link` with `prefetch={false}`; `SearchUsage.test.tsx` and `page.test.tsx` check the four labels and no `tokens_in`.)
- [x] 5.5 Check that Back and Forward between two searches restore results without a new query-log row. Verify in `e2e/vectors.spec.ts` by counting audit rows (Done, verified differently: `POST /search/vector` writes no audit or query-log row, only the retrieve routes do, so counting rows can't catch a re-run. The e2e instead checks that Back and Forward send no request for `/vectors?q=…`, the only way a search runs, and that each restored page shows its own query and token count. Green in [CI run 49683698545](https://github.com/Intelliware/opencg/actions/runs/49683698545).)

## 6. End-to-end and gates

- [ ] 6.1 Update `e2e/graph.spec.ts`: tab roles and keyboard, the renamed tab, default focus on the fixture, the map list, candidate sentences with no UUID in the tab panel, inline evidence, grouping and filters, bulk promote with a stubbed failure, bulk reject's single confirmation, keyboard review, the finished state, paging, the concept panel opened from each surface (map node, map list, Concepts row, both candidate names, a relationship in the panel) with Esc returning focus and Back closing it without a list reload, the old `concept_id` URLs, the merge picker and edit-type dialog. Verify with `make e2e`
- [x] 6.2 Update `e2e/vectors.spec.ts` and `e2e/keyboard.spec.ts` (their `tokens_in` matchers): searches in the URL, Back, grouping, entity links and "More like this". Verify with `make e2e` (Done: `keyboard.spec.ts` reads "Query tokens", and its repeated hand-off test follows the reworded scenario, where a typed search changes the URL. Green in [CI run 49683698545](https://github.com/Intelliware/opencg/actions/runs/49683698545).)
- [ ] 6.3 Add the new routes to `e2e/routes.ts` and the hydration-stress list, add the 390 px and 360 px width checks (design D14), axe with the concept panel open on the map, Concepts and Candidates tabs in both themes and at 390 px, the panel in the reduced-motion check, and remove `"redesign-admin-graph-and-vectors"` from `RedesignItem` in `e2e/a11y-exceptions.ts`. Verify with `make e2e`, `make storybook-a11y` and the full `make hydration-stress` Done for `/vectors?q=[fixture query]` (routes, hydration-stress list, axe in both themes, layout shift, 360 px width, and result widths at 390 and 360 px; e2e green in [CI run 49683698545](https://github.com/Intelliware/opencg/actions/runs/49683698545)); the graph routes, `RedesignItem` and the full hydration-stress run remain.
- [ ] 6.4 Run `make smoke` and `make e2e` against the live stack, in `oidc` and `none` modes. Verify both are green The vector half is green in `oidc` mode in [CI run 49683698545](https://github.com/Intelliware/opencg/actions/runs/49683698545); the `none`-mode run and the graph half remain.

## 7. Documentation

- [ ] 7.1 Update `docs/ADMIN_UI.md`: the graph tabs, the map's starting point and concept list, candidate review, paging, merge and edit type, vector searches in the URL, grouped results and the usage labels. Verify with `make check-docs` Done for the vector parts ("Searching by meaning on Vectors"); the graph parts remain.
- [ ] 7.2 Add the change to `CHANGELOG.md`. Verify with `make check-docs` Done for vector search; the graph page's entry remains.

## 7b. Source documents: descriptions, understanding and rating (owner request 2026-12-11)

- [x] 7b.1 In `ConceptPanel`'s source documents, show each document's description, and (after `add-document-understanding`) its quality badge; read the first document's `GET /entities/{id}` for its description, understanding and quality
- [x] 7b.2 Reuse `DescriptionEditor` from `add-entity-descriptions` for admins and `UnderstandingCard` with `RatingControl` from `add-document-understanding` on the first source document; whichever change lands last wires them in
- [ ] 7b.3 Stories (admin, reader, no understanding, hidden first source) and e2e for editing and rating from the panel Stories and the description-editing e2e are in; the rating e2e remains.

## 8. Archive

- [ ] 8.0 Run the candidate review hallway test (design, "How this change is judged") and record the times and agreement in design.md
- [ ] 8.1 Get the owner's acceptance of a walkthrough of both pages in both themes, at 1440 px and 390 px, by keyboard
- [x] 8.2 After `redesign-admin-ui` and `add-graph-entitlement` are archived, turn "Graph commands in the palette" into a MODIFIED delta of "Every primary action is in the command palette", rewriting its typed-search scenario (design D9). Verify with `openspec validate redesign-admin-graph-and-vectors --strict` (Done 2026-12-15 in the archive pull request for `redesign-admin-ui` and `add-mcp-connect-page`: the block keeps `add-mcp-connect-page`'s "Go to Connect", adds the three graph commands and their scenario, and the repeated hand-off scenario's search now changes the URL; strict validation passes.)
- [ ] 8.3 Run `openspec archive redesign-admin-graph-and-vectors` and delete the item from `ROADMAP.md` in the same pull request. Verify with `make check-roadmap`
