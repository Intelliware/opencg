## Context

See `proposal.md` for why. The constraints that shape the approach:

- **The API this UI consumes** is `add-domain-ontology`'s (design D12), on top of `add-graph-entitlement`:
  - `GET /graph/kinds`, `GET /graph/kinds/{id}` (with `aliases`, and `candidate_aliases` for callers with `graph.write` only);
  - kind writes: `POST /graph/kinds`, `PATCH /graph/kinds/{id}`, `.../promote`, `.../demote`, `DELETE`, `POST /graph/kinds/merge`, and alias promote and reject;
  - `GET /graph/concepts?kind_id=&unkinded=`, and `PATCH /graph/concepts/{id}` with `kind_id`;
  - links: `GET /graph/concepts/{id}/links`, `POST` to the same path, `PATCH /graph/links/{id}`, promote, demote and `DELETE`; `GET /graph/link-vocab`;
  - `GET /graph/lineage/{target_kind}/{target_id}`, newest first, following merges and marking backfilled rows.
- **Entitlement rules the UI must not undo** (`add-graph-entitlement` D3–D8, `add-domain-ontology` D11, D14, D17):
  - a hidden concept, kind, link or lineage target answers `404` with the same body as a missing one, for reads and writes;
  - a visible item may be a partial view: a public reader sees a concept's public name and description, and a concept whose kind is hidden reads as unkinded;
  - no response carries a withheld count or flag; lists page over visible rows with `has_more`, and `total` counts only visible rows in a bounded window;
  - a policy outage is `503` with `{"code": "policy_unavailable"}`;
  - owner-written text (a concept's description or aliases, a kind's name or definition) has no source inputs, so it reaches everyone who can see the item. A manual kind name makes the kind itself visible to every reader.
- **There is no hierarchy between concepts.** Kinds have a parent; concepts don't. The relationship vocabulary has no `broader`, and no route creates an edge without evidence. Under `add-graph-entitlement` D5 an edge with no current evidence would be hidden from everyone anyway.
- **There is no entity search by title.** `GET /entities` filters by source, classification and freshness only.
- **The admin UI today** (`services/admin-ui/`):
  - `/graph` has four tabs (Map, Concepts, Candidate review, Vocabulary) as query parameters on one page;
  - concept detail is `ConceptDetail`, shown in the map panel and under `?concept_id=`;
  - `src/app/api/proxy/graph/[...path]/route.ts` forwards any method on any `/graph/*` path with the user's token, and `src/lib/graph-actions.ts` words its permission-denied messages.
- **The redesign in PR #19** (`redesign-admin-ui`, approved, not merged) provides:
  - semantic tokens, `AppShell`, `src/lib/nav.ts` as the one list of pages, and `PageHeader` with breadcrumbs, `EmptyState` and `ErrorState`;
  - a `loading.tsx` per segment, and `pageRead()` for 401 and 403;
  - the command registry in `src/lib/commands.ts` with page actions, and the shortcut map;
  - the axe, layout-shift, phone-width, keyboard and Storybook accessibility gates, with an exceptions file that only shrinks.
- **Test users** in the bundled Keycloak: `alice` (admin, reader), `bob` (reader), `carol` (reader, legal). `add-graph-entitlement`'s e2e ingests a `confidential:legal` copy of the fixture, which `bob` can't see and `carol` can.

## Goals / Non-Goals

**Goals:**

- A curator can browse the vocabulary by kind, review what induction proposed, and trace any concept to its documents, without calling the API.
- Every screen shows exactly what the API returned for this caller, and nothing that would let a reader infer hidden material.
- The screens fit `redesign-admin-ui`'s shell, frame and gates with no exceptions-file entries.

**Non-Goals:**

- Any pipeline route, schema, wire type or Rego change. The one ask of `add-domain-ontology`, seeding `broader`, is made there (D6).
- Turtle upload and the dry-run preview (moved to `add-ontology-turtle-io`, see the proposal).
- Running induction or classification from the UI. `POST /graph/kinds/induce` exists, but the roadmap item doesn't ask for it; the CLI stays the way.
- Adding link types (`POST /graph/link-vocab`, `vocab.write`). The Vocabulary tab on `/graph` stays the place for relationship types.
- Colouring the map by kind, or community overlays (`add-graph-communities`).
- Restyling `/graph` (`redesign-admin-graph-and-vectors`), and merging concepts, which stays on `/graph` until that item replaces its `window.prompt()`.
- Disabling actions by role (`add-permission-aware-admin-actions`).

## Decisions

### D1. A top-level Ontology section with real routes

| Route | Shows |
|---|---|
| `/ontology` | The concept browser (D2) |
| `/ontology/kinds` | Kind review (D8) |
| `/ontology/kinds/[id]` | A kind page (D4) |
| `/ontology/concepts/[id]` | A concept page (D3) |

The sidebar lists Ontology in the Explore group, after Graph. Each route has a `loading.tsx`, a `metadata.title` (`"Ontology · openCG"`, `"Kinds · openCG"`, and `generateMetadata` for `"<name> · openCG"` on detail pages), and its header copy in `src/lib/pages.ts`.

*Alternatives:*

- **More tabs under `/graph`** (Kinds, plus `?concept_id=` for the concept page). The tab bar would grow to six, the baseline's "Graph page tab order" requirement would change, and a concept page under a query parameter can't have breadcrumbs, its own title or its own loading state. It would also collide with `redesign-admin-graph-and-vectors`, which is rebuilding those tabs.
- **One `/ontology` page with a side drawer for details.** It keeps context, but a drawer can't hold a lineage trail and five sections at phone width, and a concept can't be linked to or bookmarked as its own page.

The map stays on `/graph`. The ontology is the list and reading view; the map is the spatial view of the same concepts. D12 links them both ways.

### D2. The concept browser is list-first and grouped by kind

```text
/ontology?kind=<id>&state=confirmed,candidate
┌ Ontology ───────────────────────────────────────────────────────────┐
│ Browse the domain's vocabulary by kind.            [Review kinds]  │
├──────────────────┬──────────────────────────────────────────────────┤
│ ⌕ Search…     /  │ Payment rail                         Confirmed   │
│ KINDS            │ A network that moves money between accounts.     │
│ ▾ Product        │ [Confirmed] [Candidate]                          │
│   ▸ Card         │ ─────────────────────────────────────────────── │
│ ▾ Payment rail ◀ │ Interac e-Transfer     e-Transfer, INTERAC   ›   │
│   Wire           │ Lynx                   High-value system     ›   │
│ ▸ Code           │ ACSS                   Candidate             ›   │
│   Regulatory     │                                                  │
│   control  Cand. │                               [Next page ›]      │
│ Unkinded         │                                                  │
└──────────────────┴──────────────────────────────────────────────────┘
```

- **Left: the kind tree,** from one `GET /graph/kinds` read. Kinds nest under their visible parent; a kind whose parent is hidden or missing is top-level. Candidate kinds carry a "Candidate" text badge, and tombstoned kinds aren't listed. "Unkinded" is the last entry. Kinds with children have a disclosure button (`aria-expanded`); the selected kind's ancestors start open.
- **Right: the selected kind's concepts,** from `GET /graph/concepts?kind_id=<id>&state=…&limit=50&offset=…` (or `unkinded=true`). Each row shows the name, up to three aliases and the state, and links to the concept page. With no kind selected, the right pane shows the kind directory: each top-level kind's name and definition, linking to `?kind=`.
- **Search** (`?q=`) reads `GET /graph/concepts?search=` across all kinds and groups the page of results under kind headings, in tree order, with "Unkinded" last. A concept's group is the kind the API returned for this caller.
- **URL state:** `kind` (a kind ID or `unkinded`), `q`, `state` (default `confirmed,candidate`) and `offset`. Every view is a link, the back button works, and the palette can hand off to it.
- **Paging** uses the API's `has_more`: "Next page" and "Previous page" links, with no total and no page count (D10).
- **Below 768 px** the tree collapses into a "Kind: <name>" button that opens it in a sheet, and the list takes the full width.

*Alternatives:* expanding every kind inline with its first concepts costs one read per kind and gives a long page that hides the hierarchy. A flat table with a kind column is what the roadmap item calls invisible vocabulary. An ARIA `tree` widget needs a roving tab index and an arrow-key model; nested lists of links with disclosure buttons give screen-reader users the same structure with standard keys.

### D3. The concept page

```text
/ontology/concepts/<id>
Ontology › Product › Payment rail ›
Interac e-Transfer                               [Assign kind] [Edit] [⋯]
Payment rail · Confirmed                                   [Open in map]
┌ Definition ─────────────────────────────────────────────────────────┐
│ Canada's real-time person-to-person transfer service.               │
│ Aliases: e-Transfer, INTERAC e-Transfer                             │
│ Kind: Payment rail (Product › Payment rail)                         │
├ Broader ───────────────────┬ Narrower ─────────────────────────────┤
│ Real-time payment ›        │ Request money ›   Autodeposit ›       │
├ Related ────────────────────────────────────────────────────────────┤
│ depends_on   Interac network ›          related_to  Fraud check ›  │
├ Links ──────────────────────────────────────────────── [Add link] ─┤
│ documented_in  payments/etransfer-runbook.md  Confirmed        ⋯   │
│ mentioned_in   payments/fees-2026.md          Candidate  ✓ ✗   ⋯   │
├ Lineage ────────────────────────────────────────────────────────────┤
│ Extracted from payments/etransfer-runbook.md @ a1b2c3 · 3 mentions  │
│   model ollama/gemma4:31b@v3 · 2026-12-04                           │
│ Kind assigned (classification) · 2026-12-05                         │
│ Edited by alice: kind set · 2026-12-09                              │
└─────────────────────────────────────────────────────────────────────┘
```

- **Reads:** `GET /graph/concepts/{id}` (name, description, aliases, state, `kind_id`, neighbours), `GET /graph/kinds` (cached per request with React `cache()`, for the kind name and the trail), `GET /graph/concepts/{id}/links` and `GET /graph/lineage/concept/{id}`.
- **Header:** `PageHeader` with the kind trail as breadcrumbs (D5), the concept name as the `h1` (wrapping, clamped to two lines as #19 does for entity titles), "kind · state" as the description, and the actions in the header slot.
- **Sections,** each an `h2`, in this order: Definition (with aliases and kind), Broader and Narrower (D6), Related (the other neighbours, grouped by relationship type, each linking to its concept page), Links (D9) and Lineage (D7).
- **Lineage streams last.** It sits in its own `<Suspense>` with a skeleton, so a long trail doesn't hold up the page. It is the last section, so nothing below it moves when it arrives.
- "Definition" is the concept's description; the page calls it a definition because that is what curators edit it as.
- **Unkinded concepts** show "No kind" and an "Assign kind" action, whether no kind was ever assigned or the assignment is hidden from this caller (D10).

### D4. The kind page

- **Reads:** `GET /graph/kinds/{id}`, `GET /graph/kinds` (for parent and children), `GET /graph/concepts?kind_id=<id>` (first 50 visible, with paging), and `GET /graph/lineage/kind/{id}`.
- **Header:** breadcrumbs through the parent chain, the kind name as `h1`, "state · origin" as the description (origin in plain words: Induced, Code, Written by an owner, Imported), and the actions: Confirm or Reject for candidates; Rename, Edit definition, Change parent and Merge into… for any kind.
- **Sections:** Definition and aliases; Candidate aliases (only when the response has `candidate_aliases`, D8); Narrower kinds (its visible children); Concepts of this kind; Lineage. Each label (name, definition, alias) has a "Where this came from" disclosure that loads that label's lineage through the proxy on demand.

### D5. The kind trail is the breadcrumb

The trail is built from the visible kinds list: the concept's kind, then each parent up to a top-level kind. It stops at a parent that isn't in the list (hidden or tombstoned), so that kind appears top-level, as `add-domain-ontology` D11 asks ("a hidden parent shown as none"). It also stops if it meets a kind twice, so a bad parent cycle can't loop. Each crumb links to `/ontology?kind=<id>`, and the first crumb is "Ontology". Kind pages use the same trail without the last link.

### D6. Broader and narrower concepts come from a `broader` relationship

SKOS gives concepts a hierarchy (`skos:broader`) separate from their class (`rdf:type`). `add-domain-ontology` gives concepts a kind, which is the class, but no concept hierarchy. This change:

- reads broader and narrower concepts from the concept's confirmed and candidate neighbours whose relationship type is `broader`: an outgoing `broader` edge names a broader concept, and an incoming one a narrower concept;
- asks `add-domain-ontology` to seed `broader` in the relationship vocabulary (one row in `100_ontology.sql`, described as `skos:broader`, from the narrower concept to the broader one). That change is approved but not implemented, so the row costs one line there; `add-ontology-turtle-io` maps `skos:broader` onto the same type;
- lets a curator promote, demote or remove a `broader` edge, and re-type an existing relationship as `broader` (or flip its direction) through the existing `PATCH /graph/edges/{id}`, from a row's menu.

Creating a broader link between two concepts with no relationship isn't offered. No route creates an edge without evidence, and such an edge would be hidden from everyone. Turtle import is how a curated hierarchy arrives in bulk.

If the vocabulary has no `broader` type when this ships, the Broader and Narrower sections aren't rendered, and the kind trail is the only hierarchy shown. The e2e suite needs the seeded type.

*Alternatives:*

- **Show the kind hierarchy as "broader and narrower".** Kinds aren't concepts, so "Payment rail" would be listed as broader than "Interac e-Transfer" when it is its class. SKOS keeps these apart for that reason.
- **Let the owner choose which relationship types count as hierarchy.** That needs a setting or a vocabulary flag, which is a knowledge-graph change, for a choice SKOS already makes.
- **This change seeds `broader` itself,** with a `knowledge-graph` delta. That is possible, but it puts a schema row in a UI change and touches a capability this item doesn't list. It's the fallback if the owner declines the ask.

### D7. The lineage trail

`LineageTrail` renders the rows `GET /graph/lineage/...` returned, newest first, as an ordered list:

- **Each row:** the activity in plain words ("Extracted from", "Code extraction", "Kinds induced from a sample", "Kind assigned", "Matched by name", "Merged", "Edited", "Recorded at migration"), the agent (the model and prompt version, the extractor, or the principal's name), the time, and its inputs. An entity input shows the document title, source URI, revision and classification from the snapshot, and links to `/entities/<id>`. That page shows the not-found state if the entity was later purged; the snapshot stays readable here.
- **Grouping:** consecutive extraction rows from the same parent document fold into one item ("3 mentions"), which expands to its chunks. An induction row lists its sample's documents, folded after the first three.
- **Merges:** rows the API returns for an absorbed element are nested under the merge row as "Before the merge: <name>". If the absorbed element's name isn't in the response, the nested group says "Merged concept".
- **Backfilled rows** carry the note "Recorded when lineage was added. The revision shown may be later than the one this was extracted from." (`add-domain-ontology` D8).
- **Length:** the first 20 items show, with a "Show all" button. The rows are already loaded, so it makes no request.
- **Times** are formatted on the server (#19 D9b).

The trail shows the rows it was given and nothing else: no "some rows hidden", no gaps, and counts only of rows it holds (D10).

### D8. Kind review and the editing flows

All writes are client calls through `/api/proxy/graph/...`. On success they show a toast and call `router.refresh()`, so the server components re-read. Confirm-type actions take an optional reason, as edge promotion does today.

- **Kind review** (`/ontology/kinds?state=candidate`, the default; `confirmed` and `all` tabs as links). Each `KindReviewRow` shows the name, definition, origin, three example concepts (the first three from `GET /graph/concepts?kind_id=`, loaded with the row) and its candidate aliases, with these actions:
  - **Confirm:** `POST /graph/kinds/{id}/promote`. The toast says that candidate aliases still need review, because promoting a kind doesn't promote them (`add-domain-ontology` D15).
  - **Reject:** `DELETE /graph/kinds/{id}`, after a confirm dialog.
  - **Rename** and **Edit definition:** `KindEditDialog`, which sends `PATCH /graph/kinds/{id}`. The old name becomes an alias (D14 there), and the dialog says so.
  - **Change parent:** `KindPickerDialog` with "No parent", excluding the kind and its descendants.
  - **Merge into…:** `KindMergeDialog`, which picks the target kind (excluding the kind and its descendants) and sends `POST /graph/kinds/merge`. Before confirming, it says what happens: every concept of this kind moves to the target, this kind is removed, and its names become aliases of the target. It shows no number of concepts (D10). On success it opens the target's kind page.
- **Candidate aliases:** each `CandidateAliasRow` has Promote (`POST /graph/kinds/{id}/aliases/{label_id}/promote`) and Reject (`DELETE .../aliases/{label_id}`). The tooltip on Reject says that induction won't propose that alias for this kind again.
- **Kind assignment** on the concept page: "Assign kind" opens `KindPickerDialog` (confirmed kinds first, then candidates with their badge, plus "No kind"), and sends `PATCH /graph/concepts/{id}` with `kind_id` (or `null`).
- **Concept text:** "Edit" opens a dialog for the definition and aliases (`PATCH /graph/concepts/{id}`). Promote, demote and tombstone sit in the header's menu, as on the map panel.

**Owner-written text notice.** `OwnerTextNotice` appears in every dialog that writes owner text:

- concept definition and aliases: "Text you write here is shown to everyone who can see this concept."
- kind name: "A name you write is shown to everyone who can read the graph, including readers who can't see the documents this kind was induced from."
- kind definition: as for a concept, with "kind" in place of "concept".

This is the one place where a curator's action widens visibility, and the API can't warn about it.

*Alternatives:* `window.prompt()` and comma-separated IDs, as `/graph` uses today, which `redesign-admin-graph-and-vectors` is removing. Inline editing in place on the page saves a click, but the visibility notice and the merge explanation need a dialog's room and a deliberate confirm.

### D9. Link editing, with a target picker that needs no new API

The Links section lists `GET /graph/concepts/{id}/links`, grouped by link type. Each `ConceptLinkRow` shows the type, the target (the entity's title and source URI, or the IRI and label), the state, and its actions: Promote and Reject for candidates (`.../promote`, `DELETE`), Demote for confirmed links, Edit, and a "Where this came from" disclosure (lineage of the link, loaded on demand).

`LinkEditorDialog` creates (`POST /graph/concepts/{id}/links`) and edits (`PATCH /graph/links/{id}`) a link:

- **Type:** a select from `GET /graph/link-vocab`.
- **Target, one of two:**
  - **A document or code file.** The quick choices are the documents in this concept's lineage, which are entitled to this caller by construction. Or paste an entity ID, which the dialog previews (title, source URI, classification) through the existing `/api/proxy/entities/[id]` route before it can be saved.
  - **An external resource:** an `https` IRI and a label.
- **Label:** optional.
- **Errors:**
  - `422` (both or neither target) can't be sent from the form; if it comes back, it shows inline.
  - `409` shows "A link of this type to this target already exists."
  - `404` on a pasted entity shows "No document with this ID", the same text for a missing and a hidden entity.

*Alternatives:* adding `search` to `GET /entities` gives the best picker, but it is a pipeline change outside this item, with its own entitlement and count questions (`add-graph-entitlement` D7 notes `GET /entities`' total). Vector search finds chunks by meaning rather than documents by name. The lineage shortlist covers the common case, linking a concept to a document it came from.

### D10. How entitlement shows

| Situation | What the UI does |
|---|---|
| A hidden concept or kind by URL | The page frame's not-found state, the same as for a random ID: no name, no breadcrumbs beyond "Ontology", no error |
| A hidden link, lineage row, alias or neighbour | Absent. Nothing marks the gap |
| A concept whose kind is hidden | "No kind", the same as an unkinded concept, and it is listed under Unkinded |
| A kind whose parent is hidden | A top-level kind |
| Lists | Visible rows only, paged by `has_more`, with no total, no page count and no per-kind concept count |
| Lineage | The rows returned; counts only of rows held |
| `candidate_aliases` absent | The section isn't rendered. The field depends on the caller's permission, not on content |
| A write on a hidden item (`404`) | The same toast as for a missing item ("This kind no longer exists"), then a refresh |
| A write the caller may not make (`403`) | The existing `PermissionDenied` message, naming the action from `graph-actions.ts` |
| `503 policy_unavailable` on any read | `PolicyUnavailable` in place of the page body or section: "The access policy is unavailable, so nothing can be shown. Try again shortly." No partial data and no empty-state text |

- **Empty states use "to show",** not "yet" or "none exist", so the text is true for a reader who can't see everything and identical for one who can. Examples: "No kinds to show", "No concepts to show for this kind" and "No lineage to show".
- **"Review kinds" carries no count.** A count of candidates would be a visible-only number and so safe, but it would change as kinds are confirmed elsewhere, and a list is one click away.
- **Edit controls show for every role,** as on `/graph` today; a reader learns from the 403. `add-permission-aware-admin-actions` disables them when it lands.

`add-graph-entitlement` adds a policy-unavailable state to the graph pages: its server reads throw `PolicyUnavailableError` from `src/lib/policy.ts` (its I10). This change uses the same error to detect the outage. If that change also ships a shared component for the message, this change reuses it; otherwise this change adds `PolicyUnavailable` and `/graph` adopts it.

### D11. Reads, the proxy and error mapping

- **Server reads** in `src/lib/api.ts`: `listKinds`, `getKind`, `listConceptsByKind`, `getConceptLinks`, `getLineage` and `listLinkVocab`, each inside #19's `pageRead()`. Each returns `{ status: "ok", data } | { status: "missing" } | { status: "policy_unavailable" }`. `404` becomes `missing`, and the page calls `notFound()`. `503` with `code = "policy_unavailable"` becomes `policy_unavailable`, detected by `add-graph-entitlement`'s helper in `src/lib/policy.ts` so the graph and ontology pages share one rule. `401` and `403` go to `pageRead()`. Anything else throws to the error boundary. Today's `listGraphConcepts` returns an empty list on any failure; the new readers never do.
- **Client calls** use the existing catch-all `src/app/api/proxy/graph/[...path]/route.ts`, unchanged. It forwards method, body and status. `graph-actions.ts` learns the nouns `kind`, `alias` and `link` and the verbs for merge and alias review, so a 403 reads "You can't confirm this kind" rather than "promote this concept". Its unit test covers each route in `add-domain-ontology` D12.
- **Entity preview** uses the existing `/api/proxy/entities/[id]` GET.
- **Wire types** come from `@opencg/shared` (`ConceptKind`, `ConceptLink`, `LineageRow`, `LineageInput`, `LineageResponse`), added by `add-domain-ontology`.

No new proxy route is needed. A dedicated `/api/proxy/ontology/...` would duplicate the graph proxy's auth handling for the same pipeline paths.

### D12. Navigation, the palette and the map

- **Sidebar:** "Ontology" with lucide's `network` icon (the map keeps its icon), in Explore after Graph, from `src/lib/nav.ts`, with the `G K` chord ("K" for kinds; `G O` is Overview).
- **Palette commands:**
  - Go to Ontology (`G K`);
  - Review candidate kinds, which opens `/ontology/kinds?state=candidate`;
  - Find in ontology "…", which opens `/ontology?q=…`, beside #19's "Find concept", which keeps its `/graph` target;
  - page actions on a concept page: Assign kind, Edit definition, Add link, Open in map;
  - page actions on a kind page: Confirm kind, Rename kind, Change parent, Merge kind into….
  Page actions are registered as #19's page actions, shown only on their page. The registry test lists them.
- **`/`** focuses the search field on `/ontology` and `/ontology/kinds` (`data-page-search`).
- **Map to ontology:** the concept detail on `/graph` gains an "Open concept page" link to `/ontology/concepts/<id>`. `redesign-admin-graph-and-vectors` (PR #35) replaces `ConceptDetail` with a shared right-hand `ConceptPanel` slide-over; once it exists, this link is the panel's "Open full page" action. Whichever lands second rebases.
- **Ontology to map:** the concept page's "Open in map" goes to `/graph?tab=map&focus=<id>`.
- **Within the ontology (owner request, 2026-12-10):** activating a concept name in a list, search result, relationship, link or lineage row opens the shared `ConceptPanel` on the right for a quick look, with `concept=<id>` in the URL, so the list or page underneath keeps its scroll and filters. The panel shows the concept's kind and kind trail here, and its "Open full page" goes to `/ontology/concepts/<id>` for editing. Kind names still link to kind pages, and breadcrumbs still navigate. Whichever of this change, #35 and #36 lands first builds `ConceptPanel` to #35's specification; the others reuse it.

### D13. Sequencing with the redesign and the ontology API

This proposal can be reviewed and approved now. Implementation starts when two things are merged:

1. `add-domain-ontology`'s API (its tasks section 8) and wire types, which bring `add-graph-entitlement` with them;
2. `redesign-admin-ui` (PR #19).

If the API lands before #19 merges, this change waits for #19 rather than building on the old shell. Without `PageHeader`, `nav.ts`, the command registry and the gates, the screens would be built twice and judged against nothing. #19 is approved and implemented, so the wait should be short.

If #19 is abandoned, this change is revised through OpenSpec before implementation: the screens use the current `Sidebar` and Tailwind tokens, and the palette and gate requirements are dropped from its spec.

The spec delta uses ADDED requirements only. #19 rewrites the baseline's "App shell with sidebar navigation", whose scenario lists six links. So this change archives after #19, and the archive pull request turns the ADDED navigation requirement into a MODIFIED delta of the then-current "App shell with sidebar navigation", adding Ontology to its order.

`redesign-admin-graph-and-vectors` may run alongside. This change touches `/graph` only to add the "Open concept page" link (in `ConceptDetail`, or as the `ConceptPanel`'s "Open full page" once #35 lands); whichever lands second rebases.

### D14. Components

Every shared component lives in `src/components/` with a `*.stories.tsx` neighbour and a vitest. Stories cover each state that applies: default, writer and reader, partial view, empty, loading, policy unavailable, and error. Page-level client wrappers (`src/app/ontology/*Actions.tsx`) hold the fetch calls, as `GraphActions.tsx` does, and need no stories.

| Component | What it is |
|---|---|
| `KindTree` | The kind hierarchy as nested lists of links with disclosure buttons |
| `KindBadge` | A kind's name with its state and origin as text |
| `KindDirectory` | Top-level kinds with definitions, for `/ontology` with no kind selected |
| `OntologyConceptRow` | A concept in a list: name, aliases, state, link to its page |
| `ConceptOverview` | Definition, aliases and kind with the trail |
| `ConceptHierarchy` | The Broader and Narrower lists, with row menus |
| `ConceptRelations` | Other neighbours grouped by relationship type |
| `ConceptLinkRow` | One link with its actions and lineage disclosure |
| `LinkEditorDialog` | Create or edit a link |
| `EntityTargetPicker` | Lineage shortlist, pasted ID with preview |
| `LineageTrail` | The lineage list, grouped and foldable |
| `KindReviewRow` | A candidate kind with examples, aliases and actions |
| `CandidateAliasRow` | One candidate alias with Promote and Reject |
| `KindPickerDialog` | `cmdk` list of visible kinds in a Radix dialog |
| `KindEditDialog` | Rename, edit the definition |
| `KindMergeDialog` | Merge target and explanation |
| `OwnerTextNotice` | The visibility notice for owner text |
| `PolicyUnavailable` | Only if `add-graph-entitlement` doesn't provide one |

`KindPickerDialog` filters the kinds it already holds, so it makes no request while typing.

### D15. Accessibility, states and layout

- **Structure:** one `h1` per page, `h2` sections, no skipped levels. The kind tree is a `nav` labelled "Kinds", with `aria-current` on the selected kind. Lineage is an `ol` with `time` elements.
- **State is never colour alone:** "Confirmed", "Candidate" and "Tombstoned" are text badges, with the status tokens as a second cue.
- **Dialogs** are Radix dialogs with a title and a description. Focus returns to the opener through #19's `useReturnFocus`, and the first field is focused on open. The merge and reject dialogs focus Cancel first.
- **Keyboard:** every action is reachable by Tab. Row menus are Radix dropdowns. Disclosure buttons use Enter and Space. Icon buttons are at least 24 × 24 px and have names ("Promote alias e-Transfer").
- **Loading:** each segment's `loading.tsx` renders the real header where it's static and skeletons of final height: the tree column at its fixed width, rows at 32 px, and a two-line title slot on detail pages. Lineage has its own skeleton inside its `Suspense`.
- **Errors:** route failures go to #19's error boundary. Mutation failures show a toast with the message, except the inline form errors in D9.
- **Phone width:** the tree moves into a sheet (D2), long names wrap, and link targets and source URIs break anywhere, so no page scrolls sideways at 360 px.
- **Reduced motion:** the disclosures and dialogs use #19's motion tokens.

### D16. How this change is judged

It isn't a benchmark row; it changes no retrieval result. It is kept when all of these hold:

- vitest for the readers' status mapping, the kind trail (hidden parent, cycle), search grouping, lineage grouping, `graph-actions` wording and every component;
- `make storybook-a11y` in both themes, with no exceptions entry for a new component;
- #19's route gates (axe in both themes, layout shift below 0.1 with the 0.01 target reported, 360 px width, keyboard) on `/ontology`, `/ontology?kind=`, `/ontology/kinds`, a kind page and a concept page, with no exceptions entry;
- `e2e/ontology.spec.ts` green in `oidc` mode, run as each role (the spec's e2e requirement), and its admin flows green in `none` mode, with the role tests skipped and the reason stated;
- `make smoke`, `make e2e` and the full `make hydration-stress`, with the ontology routes in its list;
- the owner runs `add-domain-ontology`'s precision review (50 random kind assignments, its D10) in these screens without calling the API, and accepts a walkthrough in both themes and at phone width.

The policy outage can't be produced on the shared stack, because stopping OPA is off limits. The readers' vitest and a story for each page body cover it.

## Risks / Trade-offs

- **[A manual kind name publishes a kind that was hidden]** → This is `add-domain-ontology`'s rule (D14), and it is deliberate. The rename dialog states it in plain words (D8), and the e2e checks that the notice is shown.
- **[The concept page makes four reads plus one for kinds]** → They run in parallel. Lineage streams in its own `Suspense`. The kinds list is cached per request and small (tens to hundreds).
- **[Large lineage trails]** → One row per mention can mean hundreds of rows for a common concept. Grouping by document and "Show all" keep the page short. If the API adds paging, `LineageTrail` reads it without a spec change.
- **[Search groups only the current page]** → Groups are built from one page of 50 results, so a kind can appear on two pages. That is honest about paging and needs no extra reads.
- **[Broader and narrower depend on a seed in another change]** → If `add-domain-ontology` doesn't seed `broader`, the sections don't render (D6), and the fallback is a small `knowledge-graph` delta here. The owner decides.
- **[No entity search for link targets]** → The lineage shortlist and pasted IDs cover the common case. A search is a follow-up for the pipeline.
- **[Readers see edit controls]** → As on `/graph` today; the 403 message names the action. `add-permission-aware-admin-actions` fixes it for every page at once.
- **[The e2e needs induced kinds per classification]** → The chat stub gets a canned induction response whose kind names carry the run ID, and the e2e overlay lowers `min_new_concepts`, so the suite touches only the current run's kinds. A candidate alias is seeded with the fixture's `sql()` helper if consolidation can't be made to propose one deterministically.
- **[Collision with `redesign-admin-graph-and-vectors`]** → The overlap is one link in `ConceptDetail`. Whichever lands second rebases.

## Migration Plan

There is no data or API change. The new routes appear with the next admin UI image. Rolling back means reverting the pull request; the ontology stays reachable through the API, as before.
