Roadmap item: [`add-ontology-admin-ui`](../../../ROADMAP.md#add-ontology-admin-ui)

## Why

Roadmap item `add-ontology-admin-ui` (Next band). The graph pages show a force-directed map and a flat concept list. `add-domain-ontology` gives concepts a kind, typed links and a lineage trail, but only through the API. The people who curate the domain's vocabulary can't see its kinds, can't review what induction proposed, and can't answer "where did this concept come from?" without calling routes by hand.

This item is outside the Now band's benchmark programme. It doesn't change retrieval. It is the review surface that `add-domain-ontology`'s own acceptance depends on: that change's precision check has an owner judge kind assignments, and its open question (is one kind per concept enough?) is answered by watching owners use this screen. Kinds that nobody can review stay candidates, and strict grounding then ignores them.

## What Changes

- **A new Ontology section** at `/ontology`, in the sidebar's Explore group after Graph, with real routes rather than more tabs under `/graph`:
  - `/ontology`: a list-first concept browser. A kind tree on the left (the kind hierarchy, plus an "Unkinded" group), and the selected kind's concepts on the right. Search results are grouped under kind headings. All state is in the URL.
  - `/ontology/kinds`: kind review. Kinds by state, candidates first, with their candidate aliases.
  - `/ontology/kinds/[id]`: a kind page with its name, definition, aliases, parent and child kinds, origin, state, its concepts and its lineage.
  - `/ontology/concepts/[id]`: a concept page with its definition, aliases, kind and the kind trail, broader and narrower concepts, other relationships, links and lineage trail.
- **Editing flows**, all through existing `add-domain-ontology` and graph routes:
  - kinds: confirm, reject, rename, edit the definition, change the parent, and merge into another kind;
  - candidate aliases: promote or reject, one by one;
  - concepts: assign or clear a kind; edit the definition and aliases; promote, demote and tombstone;
  - links: create, edit (type, label, target), promote, demote and remove;
  - broader and narrower: promote, demote, remove, and re-type an existing relationship as `broader`.
- **Entitlement shown honestly.** Hidden kinds, concepts and links look missing. Partial views show only what the API returns, with no hint that anything was withheld. A policy outage shows its own state, never an empty list. Owner-written text carries a notice that everyone who can see the item will see it.
- **Navigation.** Breadcrumbs follow the kind trail. Kind names link to kind pages; concept names open the shared right-hand concept panel (from `redesign-admin-graph-and-vectors`) for a quick look, whose "Open full page" opens the concept page (owner request, 2026-12-10). Concept pages link to the map ("Open in map"), and the map's detail panel and the Concepts tab link back. The command palette gains "Go to Ontology" (`G K`), "Find in ontology", "Review candidate kinds" and page actions.
- **Coverage.** A story for every new shared component, the Storybook and route accessibility gates from `redesign-admin-ui`, and an e2e suite run as `alice`, `bob` and `carol` in `oidc` mode.
- **Turtle upload moves to `add-ontology-turtle-io`.** The roadmap item allowed it as a later phase "once `add-ontology-turtle-io` lands". That item hasn't designed its import API or dry-run response, so a screen built here would either wait inside this change or pre-empt that design. This pull request moves the upload page into `add-ontology-turtle-io`'s Scope (adding `admin-ui` to its capabilities) and removes it from this item's Scope.
- **No new pipeline route, schema or wire type.** The existing graph proxy already forwards every `/graph/*` path.

## Capabilities

### New Capabilities

None. The ontology screens extend the admin UI.

### Modified Capabilities

- `admin-ui`:
  - the Ontology section and its four routes;
  - the concept browser, kind page and concept page;
  - kind review, alias review, kind assignment, link editing and broader-relationship review;
  - how hidden items, partial views and policy outages appear;
  - navigation, breadcrumbs, palette entries and links from the graph pages;
  - Storybook, accessibility and e2e coverage of the new screens.

## Impact

- **Admin UI:** new routes under `services/admin-ui/src/app/ontology/`, new readers in `src/lib/api.ts`, wording for kinds, links and aliases in `src/lib/graph-actions.ts`, about fifteen new components in `src/components/` with stories and tests, entries in `src/lib/nav.ts`, `src/lib/commands.ts` and `src/lib/shortcuts.ts`, and an "Open concept page" link in `ConceptDetail` and `ConceptRow`.
- **Tests:** `e2e/ontology.spec.ts`; the ontology routes added to the accessibility, layout and hydration-stress route lists; the e2e chat stub gains a canned kind-induction response, and the e2e overlay lowers the induction threshold.
- **Docs:** `docs/ADMIN_UI.md` (the new screens and shortcut), the README's admin UI line, and the "Admin UI pages" line in `AGENTS.md` and its three copies.
- **Dependencies:** none added. Pickers reuse `cmdk` and the Radix dialog from `redesign-admin-ui`.
- **Depends on:**
  - `add-domain-ontology` (its API), and through it `add-graph-entitlement`;
  - `redesign-admin-ui` (PR #19): the shell, page frame, palette and gates. It is approved but not merged, and it isn't on this branch's roadmap, so it isn't listed in `Depends on`. Design D13 sets the order.
- **Asks of `add-domain-ontology`:** seed `broader` in the relationship vocabulary (design D6). It maps to `skos:broader`, which `add-ontology-turtle-io` needs as well.
- **Neighbouring items:**
  - `add-ontology-turtle-io` gains the upload page.
  - `redesign-admin-graph-and-vectors` restyles `/graph`; this change only adds links there, and whichever lands second rebases.
  - `add-permission-aware-admin-actions` later disables edit controls a reader can't use. Until then a 403 is handled as today.
  - `add-fibo-seed`'s imported kinds show with origin "Imported" and need nothing more.
  - `add-graph-communities` stays on the map.
  - `add-document-links` imports declared links, and they appear in the Links section.
