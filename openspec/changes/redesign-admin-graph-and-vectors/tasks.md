## 1. Roadmap and sequencing

- [x] 1.1 Set `redesign-admin-graph-and-vectors` in `ROADMAP.md` to `proposed` with Owner `emphilip`; extend its Scope with the audit findings in proposal.md's "Scope changes", its Capabilities with `knowledge-graph` and `vector-index`, and its `Depends on` with `add-graph-entitlement`. Verify with `make check-roadmap` and `openspec validate redesign-admin-graph-and-vectors --strict`
- [ ] 1.2 On the owner's approval, set the item to `in-progress` and record the answers to the Open Questions in design.md. Verify with `make check-roadmap`
- [ ] 1.3 Confirm `redesign-admin-ui` (#19) is merged, and rebase this branch on `main`. Verify that `openspec list` no longer shows `redesign-admin-ui` as in flight or that its archive is scheduled before this change's
- [ ] 1.4 Confirm `add-graph-entitlement` (#25) and `surface-admin-write-errors` are merged (design D1), and add `surface-admin-write-errors` to the item's `Depends on`. Verify with `make check-roadmap`
- [ ] 1.5 If `add-ontology-admin-ui` (#26) has landed, rebase its "Open concept page" links in `ConceptDetail` and `ConceptRow` into the rewritten components. Verify its e2e still passes

## 2. Graph tabs, paging and in-tab detail (admin UI)

- [ ] 2.1 Add `GraphTabs` (Radix Tabs, `activationMode="manual"`, URL-driven, labels Map, Concepts, Candidates, Vocabulary) with stories for each tab and the pending state, and use it in `graph/page.tsx` and `graph/loading.tsx` (design D2). Verify with a vitest for arrow, Home, End and Enter, and that the tab list fits at 360 px in Storybook
- [ ] 2.2 Add `ListPager` with stories (first, middle, last, past the end) and wire `?page=` into the Concepts and Candidates tabs, sending `offset` and reading `has_more` (design D8). Verify with vitest on the offsets and disabled states
- [ ] 2.3 Render concept detail inside the Concepts tab at `/graph?tab=concepts&concept_id=<id>`, with "Back to concepts" keeping `search` and `page`, and "Open in map"; keep `/graph?concept_id=<id>` working. Verify with vitest on the links
- [ ] 2.4 Add "Browse concepts", "Review candidate relationships" and "Manage relationship types" to `src/lib/commands.ts` and the registry test (design D13). Verify with `pnpm --filter @opencg/admin-ui test`

## 3. Graph API: names and titles (pipeline, shared)

- [ ] 3.1 In `storage/graph.py`, add `from_concept_name` and `to_concept_name` to `list_edges` items from `add-graph-entitlement`'s projection, and `evidence` (`entity_id`, `title`, `source_uri`, from `opencg.entity`) to edge items and neighbours for the entitled evidence IDs only (design D5). Verify with fake `_Pool` / `_Conn` tests that record the SQL and arguments
- [ ] 3.2 Add pipeline tests on #25's `confidential:legal` fixture: a reader without `legal` gets projected names and only public evidence; a caller with `legal` gets both. Verify with `uv run pytest services/pipeline`
- [ ] 3.3 Add the fields to `RelationshipEdge` list items and `Neighbour` in `packages/shared` and the Python mirrors, and document them in `docs/API.md`. Verify with `pnpm -r typecheck`

## 4. Map and candidate review (admin UI)

- [ ] 4.1 Pick the default focus on the server from `GET /graph/edges` (confirmed, then candidate with candidates on and a note, then a list-first empty state) (design D3). Verify with vitest for each of the four cases
- [ ] 4.2 Add `MapConceptList` and `MapLegend` with stories, the canvas's `role="img"` label, and the "Show candidate relationships" switch (design D4). Verify with a vitest that activating a list row focuses the concept as a node click does
- [ ] 4.3 Add `EvidenceLinks` with stories (title, URI fallback, untitled, overflow) and use it in `NeighbourRow` and `CandidateEdgeRow` (design D5). Verify with vitest
- [ ] 4.4 Rewrite `CandidateEdgeRow` with concept names, a stacked layout below 768 px and a "More actions" menu; add the tab's explanation (design D6). Update its stories with a 390 px viewport. Verify that no row overflows in Storybook at 360 px
- [ ] 4.5 Add `ConceptPicker` and `EditTypeDialog` with stories, replacing both `window.prompt()` calls and using `surface-admin-write-errors`' helper (design D7); add a vitest that fails if `prompt(` appears in `src/`. Verify with `pnpm --filter @opencg/admin-ui test`

## 5. Vector search (pipeline, shared, admin UI)

- [ ] 5.1 Return `parent_entity_id` and `chunk_index` on each `POST /search/vector` hit from the Qdrant payload, with `VectorSearchHit` updated in `packages/shared`, the Python mirror and `docs/API.md` (design D10). Verify with a pipeline test that hits, order and count are unchanged
- [ ] 5.2 Make the form navigate to `/vectors?q=…&k=…`, run every search on the server page, and remove the client search path (design D9). Verify with `vectors/page.test.tsx` cases for `k` defaults and clamping and the origin guard
- [ ] 5.3 Add `VectorResultGroup` with stories (one passage, several) grouping by `parent_entity_id`, with entity links and the count line (design D10). Verify with vitest on grouping order and counts
- [ ] 5.4 Rename "show neighbours" to "More like this" as a URL navigation (design D11), and add `SearchUsage` with stories (priced, unpriced) replacing the raw usage labels (design D12). Verify with vitest that no `tokens_in` text renders
- [ ] 5.5 Check that Back and Forward between two searches restore results without a new query-log row. Verify in `e2e/vectors.spec.ts` by counting audit rows

## 6. End-to-end and gates

- [ ] 6.1 Update `e2e/graph.spec.ts`: tab roles and keyboard, the renamed tab, default focus on the fixture, the map list, names on candidate rows, evidence titles, paging, in-tab detail, the merge picker and edit-type dialog. Verify with `make e2e`
- [ ] 6.2 Update `e2e/vectors.spec.ts` and `e2e/keyboard.spec.ts` (their `tokens_in` matchers): searches in the URL, Back, grouping, entity links and "More like this". Verify with `make e2e`
- [ ] 6.3 Add the new routes to `e2e/routes.ts` and the hydration-stress list, add the 390 px and 360 px width checks (design D14), and remove `"redesign-admin-graph-and-vectors"` from `RedesignItem` in `e2e/a11y-exceptions.ts`. Verify with `make e2e`, `make storybook-a11y` and the full `make hydration-stress`
- [ ] 6.4 Run `make smoke` and `make e2e` against the live stack, in `oidc` and `none` modes. Verify both are green

## 7. Documentation

- [ ] 7.1 Update `docs/ADMIN_UI.md`: the graph tabs, the map's starting point and concept list, candidate review, paging, merge and edit type, vector searches in the URL, grouped results and the usage labels. Verify with `make check-docs`
- [ ] 7.2 Add the change to `CHANGELOG.md`. Verify with `make check-docs`

## 8. Archive

- [ ] 8.1 Get the owner's acceptance of a walkthrough of both pages in both themes, at 1440 px and 390 px, by keyboard
- [ ] 8.2 After `redesign-admin-ui` and `add-graph-entitlement` are archived, turn "Graph commands in the palette" into a MODIFIED delta of "Every primary action is in the command palette", rewriting its typed-search scenario (design D9). Verify with `openspec validate redesign-admin-graph-and-vectors --strict`
- [ ] 8.3 Run `openspec archive redesign-admin-graph-and-vectors` and delete the item from `ROADMAP.md` in the same pull request. Verify with `make check-roadmap`
