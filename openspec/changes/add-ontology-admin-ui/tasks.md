## 1. Roadmap and prerequisites

- [x] 1.1 Set the `add-ontology-admin-ui` roadmap item to `proposed` with Owner `emphilip`, move Turtle upload from its Scope to `add-ontology-turtle-io`'s (adding `admin-ui` to that item's capabilities), in this pull request; `make check-roadmap` passes.
- [x] 1.2 Once the owner approves, set the item to `in-progress`; `make check-roadmap` passes. Approved 2026-12-10, including the `broader` ask (D6), which `add-domain-ontology` now seeds. Re-approved 2026-12-11 with the concept panel added (owner: "approved on all").
- [x] 1.3 Confirm `add-domain-ontology`'s API (its tasks section 8) and wire types are on `development` (the integration branch; `main` lags by policy), with `add-graph-entitlement` before it (design D13). Check by reading the pipeline routes, `ROUTE_ACTIONS` and the shared types. Checked 2026-12-18 by reading the code on `development` (no stack): `ontology_routes.py` serves every route in `add-domain-ontology` D12 (kinds read and write, kind merge and alias promote/reject, concept links, `PATCH /graph/links/{id}`, `/graph/link-vocab`, `/graph/lineage/{target_kind}/{target_id}`); `GET /graph/concepts` takes `kind_id` and `unkinded`; every route has a `security.py` `ROUTE_ACTIONS` entry; `ConceptKind`, `ConceptLink`, `LineageRow`, `LineageInput` and `LineageResponse` are in `packages/shared`; `add-graph-entitlement` is there too (`src/lib/policy.ts`, `PolicyUnavailable`).
- [x] 1.4 Confirm `redesign-admin-ui` (PR #19) is on `development`: `PageHeader`, `src/lib/nav.ts`, `src/lib/commands.ts` and `make storybook-a11y` exist on `development`. If #19 was abandoned, stop and revise this change through OpenSpec first (D13). Checked 2026-12-18 on `development`: `PageHeader`, `EmptyState`, `ErrorState`, `src/lib/nav.ts`, `src/lib/commands.ts`, `src/components/ConceptPanel.tsx` and the `storybook-a11y` make target all exist, and `make storybook-a11y`'s script ran green here (328 stories, both themes).
- [x] 1.5 Confirm `broader` is in the seeded relationship vocabulary (D6). If the owner declined that ask, add the `knowledge-graph` delta here and get it approved before phase 5; check by reading the seed. Checked 2026-12-18: `infra/postgres/init/100_ontology.sql` seeds `broader` (and `narrower`, its inverse) in the relationship vocabulary, so D6 needs no `knowledge-graph` delta. Read from the seed, not `GET /graph/vocab`.

## 2. Reads and proxy wording

- [x] 2.1 Add `listKinds`, `getKind`, `listConceptsByKind`, `getConceptLinks`, `getLineage` and `listLinkVocab` to `src/lib/api.ts`, each in `pageRead()` and returning `ok`, `missing` or `policy_unavailable` (D11), detecting the outage with `src/lib/policy.ts` from `add-graph-entitlement`; `listKinds` wrapped in `cache()`. Verify with a vitest per reader for 200, 404, 503 `policy_unavailable`, another 503 (throws) and 403 (goes to `pageRead()`). `api.ts` adds the six readers; `api.test.ts` covers each for 200, 404, 503 `policy_unavailable`, another 503 (throws) and 403 (goes to `pageRead()`), plus the query strings. The detection reuses `isPolicyUnavailable` from `policy.ts`; `listKinds` is in `cache()`.
- [x] 2.2 Teach `src/lib/graph-actions.ts` the kind, alias and link nouns and the merge and alias-review verbs. Verify with a vitest covering every write route in `add-domain-ontology` D12 (for example "confirm this kind", "reject this alias", "edit this link"). `graph-actions.ts` learns kind, alias, link and link-type nouns and the merge, induce and alias-review verbs; `graph-actions.test.ts` covers every write route in D12 (22 cases).
- [x] 2.3 Add pure helpers: the kind trail (stops at a missing parent or a repeat), the kind tree (nested by visible parent), search grouping by kind, and lineage grouping (document folds, merge nesting). Verify each with vitest, including a hidden parent and a parent cycle. `src/lib/ontology.ts` (`kindTrail`, `kindTree`, `kindAndDescendants`, `groupConceptsByKind`, `groupLineage`, `splitNeighbours`); `ontology.test.ts` covers a hidden parent, a parent cycle, a tombstoned kind, merge nesting and document folds.

## 3. Components and stories

- [x] 3.1 `KindBadge`, `KindTree`, `KindDirectory` and `OntologyConceptRow`, each with stories (default, empty, candidate, deep tree, phone sheet) and a vitest; the tree has `aria-current` and `aria-expanded`. Verify with `pnpm --filter @opencg/admin-ui test` and `make storybook-a11y`. `KindBadge`, `KindTree`, `KindDirectory`, `OntologyConceptRow` with stories (default, empty, candidate, deep tree, phone width) and vitests (`aria-current`, `aria-expanded`); `pnpm --filter @opencg/admin-ui test` passes and `make storybook-a11y`'s script passes in both themes. The phone story shows the tree at 320 px; the sheet itself is built with the route in 4.1.
- [x] 3.2 `ConceptOverview`, `ConceptHierarchy` and `ConceptRelations`, with stories for unkinded, partial view, no `broader` type and long names. Verify with vitest and `make storybook-a11y`. `ConceptOverview`, `ConceptHierarchy` (with an optional `renderMenu` slot for 5.3) and `ConceptRelations`, with stories for unkinded, partial view, no `broader` type and long names; vitest and the a11y script pass.
- [x] 3.3 `LineageTrail`, with stories for extraction, induction, merge nesting, a backfilled row, more than 20 items and empty ("No lineage to show"). Verify with a vitest that "Show all" makes no request and that no text mentions hidden or withheld rows. `LineageTrail` with stories for extraction, folded mentions, induction, merge nesting, a backfilled row, 26 items and empty; its vitest checks "Show all" makes no `fetch` and that no text says hidden, withheld or restricted; a11y script passes.
- [ ] 3.4 `ConceptLinkRow`, `LinkEditorDialog` and `EntityTargetPicker`, with stories for entity and IRI targets, a pasted-ID preview, a `404` preview, a `409` error and the candidate actions. Verify with vitest that Save stays disabled until exactly one target is set.
- [ ] 3.5 `KindReviewRow`, `CandidateAliasRow`, `KindPickerDialog`, `KindEditDialog`, `KindMergeDialog` and `OwnerTextNotice`, with writer and reader stories (with and without `candidate_aliases`). Verify with vitest that the picker filters without a request and excludes the kind and its descendants, and that the merge dialog shows no count.
- [ ] 3.6 `PolicyUnavailable`, unless `add-graph-entitlement` shipped one (then reuse it), with a story. Verify with `make storybook-a11y` in both themes and no exceptions entry.

## 4. Routes and navigation

- [ ] 4.1 `/ontology` with the tree, kind list, directory, search grouping and URL state (`kind`, `q`, `state`, `offset`), and its `loading.tsx`. Verify with a vitest page render for each URL state and for `policy_unavailable`.
- [ ] 4.2 `/ontology/concepts/[id]` with `generateMetadata`, breadcrumbs from the kind trail, the sections in D3, lineage in its own `Suspense`, and `notFound()` for `missing`. Verify with a vitest render of a full, a partial and a missing concept.
- [ ] 4.3 `/ontology/kinds/[id]` and `/ontology/kinds` (state tabs as links, candidates default). Verify with vitest renders, including a kind whose parent is hidden and a response without `candidate_aliases`.
- [ ] 4.4 Add Ontology to `src/lib/nav.ts` (Explore, after Graph, `G K`), and its header copy to `src/lib/pages.ts`; update `Sidebar.test.tsx`, `e2e/navigation.spec.ts` and the shortcuts docs test. Verify with `pnpm --filter @opencg/admin-ui test`.
- [ ] 4.5 Register "Go to Ontology", "Review candidate kinds", "Find in ontology" and the concept and kind page actions in `src/lib/commands.ts`; `data-page-search` on the two search fields. Verify with the registry test and a keyboard e2e for `G K` and the hand-off.
- [ ] 4.6 Add "Open concept page" to `ConceptDetail` and "Open in map" to the concept page; update `ConceptDetail.stories.tsx` and its test. Verify with vitest and the existing `e2e/graph.spec.ts`.
- [ ] 4.7 Concept names on the ontology screens (lists, search results, relationships, links, lineage rows) open the shared `ConceptPanel` with `concept=<id>`, showing kind and kind trail; its "Open full page" goes to `/ontology/concepts/<id>`. Reuse the panel if PR #35 or #36 has landed, else build it to #35's specification with its stories. Verify with an e2e step: open a concept from `/ontology`, check the list keeps its scroll, press `Esc`, and check focus returns.

## 5. Editing flows

- [ ] 5.1 `src/app/ontology/KindActions.tsx`: confirm, reject, rename, edit definition, change parent and merge through the proxy, each with a toast, `router.refresh()` and the shared `404` message. Verify with vitest that each sends the right method, path and body.
- [ ] 5.2 Alias promote and reject. Verify with vitest that both call the alias routes and that a rejected alias disappears after refresh.
- [ ] 5.3 `src/app/ontology/ConceptActions.tsx`: assign or clear a kind, edit definition and aliases (with the notice), promote, demote, tombstone, and the `broader` row menu (promote, demote, remove, re-type, flip) through `PATCH /graph/edges/{id}`. Verify with vitest for each call.
- [ ] 5.4 Link create, edit, promote, demote and remove, with inline `409` and `422` errors. Verify with vitest for each call and error.

## 6. End-to-end and gates

- [ ] 6.1 Give the e2e chat stub a canned kind-induction response whose kind names carry the run ID, set `OPENCG__GRAPH__ONTOLOGY__MIN_NEW_CONCEPTS=1` in `docker-compose.e2e.yml`, and run `induce-kinds` for the run and its legal copy in global setup. Seed a candidate alias with the fixture's `sql()` helper if consolidation can't propose one deterministically. Verify that global setup prints both runs' kinds.
- [ ] 6.2 `e2e/ontology.spec.ts` as `alice`: browse by kind, search grouping, confirm, rename (notice shown, old name becomes an alias), merge, alias promote and reject, assign a kind, link create, edit and promote, and re-type a relationship as `broader`. Verify that it passes in `oidc` and `none` modes.
- [ ] 6.3 The role tests in `e2e/ontology.spec.ts`: `bob` sees no legal kind or concept, gets the not-found state for both URLs (compared with a random ID), sees no legal lineage row, and is refused a confirm; `carol` sees the legal kind and its lineage. Skipped in `none` mode with the reason. Verify that it passes in `oidc` mode.
- [ ] 6.4 Add the five ontology views to `e2e/a11y.spec.ts` and `e2e/layout.spec.ts`, and the ontology routes to `scripts/hydration-stress.cjs`. Verify that `make e2e` passes with no exceptions entry and that `make hydration-stress` runs them.

## 7. Documentation

- [ ] 7.1 `docs/ADMIN_UI.md`: the Ontology screens, the `G K` shortcut and the visibility notice in plain words; the README's admin UI line; the "Admin UI pages" line in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md`. Verify with `make check-docs` and `make check-agent-guides`.

## 8. Verification

- [ ] 8.1 `make ci-static`, `make storybook-a11y`, `make smoke`, `make e2e` (`oidc`, then `none`) and the full `make hydration-stress` are green on the live stack.
- [ ] 8.2 The owner runs `add-domain-ontology`'s precision review (50 random kind assignments) in these screens without calling the API, and accepts a walkthrough in both themes and at 360 px. Record the result in this change folder.

## Workflow follow-up

- After `redesign-admin-ui` is archived, turn the ADDED "Ontology in the navigation and command palette" requirement's sidebar order into a MODIFIED delta of the then-current "App shell with sidebar navigation" (design D13), and re-run `openspec validate add-ontology-admin-ui --strict`.
- When the change ships, run `openspec archive add-ontology-admin-ui` and delete its `ROADMAP.md` item in the same pull request; `make check-roadmap` passes.
