## Why

Roadmap item `add-entity-descriptions` (Now band), from the owner's request of 2026-12-10: "Entities should have a description as well so it's easier to see how they relate to each other."

An entity is a catalogue document or one of its chunks (`opencg.entity`). The admin UI's entity list and entity page show only its title, source and classification. To learn what a document is about, a reader opens its body; to see how two documents relate, they open both.

The information is already in the catalogue, unread:

- **Corpus documents** (1,524 live parents) all start with YAML front matter that includes a one-line `summary` (median 118 characters, longest 245), a `doc_type` (27 values: policy, sop, runbook, calculation-methodology …), an `owner`, a version, dates, and declared links (`related` on all of them, `refers_to` on 912). Ingestion stores the front matter verbatim in `body` and reads only `title` from it.
- **Demo-pack documents** (32) have no front matter, but every one opens with a heading, a block of `Owner:` / `Version:` lines and then a plain paragraph that says what the document is for.
- **Code files** carry a module docstring or a leading comment.

`design.md` records the survey behind these numbers.

### Why Now

This item sits in Now but outside the benchmark programme, like the admin redesign items. It changes no retrieval, embedding, fragment or MCP behaviour, so it neither moves a benchmark arm nor waits for one. It is Now because:

- every reader of the admin UI and every demo audience sees an entity list today, and a description is the cheapest way to make it legible;
- it costs no model calls and no re-ingest: descriptions come from text already stored;
- it gives the redesigned entity pages (`redesign-admin-data-pages`, PR [#36](https://github.com/Intelliware/opencg/pull/36)) and the "Related documents" view (`add-document-links`) the fields they need.

## What Changes

- **A `description` on every entity**, derived at ingest by a deterministic rule with no model call:
  1. the front-matter `summary`, else its `description`;
  2. else, for Markdown and plain text, the first prose paragraph, skipping headings, fenced and indented code, lists, tables, quotes, HTML and blocks of `Label: value` lines;
  3. else, for code and configuration files, the module docstring or the leading comment block, skipping shebangs and licence headers;
  4. else none (`null`).

  The text is made plain (inline Markdown removed, whitespace collapsed) and clipped to at most 300 characters, at a sentence end where one falls late enough. Chunks get their own description by the same rule applied to the chunk's text; a chunk's document description is shown through its lineage. `metadata.description_source` records which rule produced it.
- **Parsed front matter.** Parent documents get `metadata.front_matter`: a whitelisted, size-capped set of scalar and list keys (`id`, `doc_type`, `division`, `version`, `effective`, `review`, `related`, `refers_to`, `supersedes`, `superseded_by`, `policies`, `systems`, `products`, `committees`). The front-matter `owner` goes into the entity's existing, so far unused, `owner` column, on the document and its chunks. Front-matter `classification` is never stored or used: the run's classification stays authoritative.
- **Storage:** a nullable `description TEXT` column on `opencg.entity`, added by a new idempotent init script `095_entity_description.sql`, applied to existing volumes with `make db-apply` and checked by `/readyz`.
- **Backfill without re-ingest:** `make backfill-descriptions` (an ingestion CLI subcommand) recomputes description, front matter and owner from each row's stored `body` and updates only rows whose values differ. A second run changes nothing.
- **API:** `GET /entities` items gain `description`, `owner` and `doc_type`; `GET /entities/{id}` gains the same, and its lineage parent and children gain `description`. Wire types change in `packages/shared` and `opencg_shared/types.py`. The fields follow the entity's own entitlement: a hidden entity's description is hidden with it.
- **A minimal display on today's admin UI:** one line of description under the title in the entity list, and a Description row (with document type and owner when present) on the entity page. The full design of these pages, including "Concepts in this document", belongs to `redesign-admin-data-pages`.

### Not in this change

- **Retrieval and MCP.** Descriptions are not embedded, not in the keyword index, not in fragments and not returned by MCP tools. Each would change what the benchmark arms see, so each needs its own benchmark row. Listed as a follow-up in `design.md`.
- **Relations as graph edges.** Declared links (`related`, `refers_to`, Markdown links) becoming graph edges is `add-document-links`. This change only parses and stores them.
- **The redesigned entity pages.** Their layout, document type and owner display and "Concepts in this document" are being added to `redesign-admin-data-pages` (PR [#36](https://github.com/Intelliware/opencg/pull/36)), which consumes this change's API fields.
- **Model-written summaries.** Rejected for now (design D1).

## Roadmap edits in this pull request

- **New item** `add-entity-descriptions` in Now, status `proposed`, owner `emphilip`.
- **`add-document-links` Scope gains one sentence:** the admin UI's entity page shows a document's declared links as "Related documents", resolved to entities and subject to entitlement. The owner asked to see how entities relate; descriptions say what each one is, but the relation itself is the declared link. That item already imports the links and resolves names to IDs under entitlement, so showing them on the entity page is the smallest step from there, and it keeps relations out of this change, which has no graph or entitlement work of its own.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ingestion`: new requirements for deriving the entity description, parsing front matter into metadata and the owner column, and the backfill subcommand.
- `catalog-store`: new requirements for the `description` column and its init script, and for writing description and owner on upsert.
- `retrieval-pipeline`: new requirement that the entity read endpoints return `description`, `owner` and `doc_type` under the entity's entitlement, and that readiness checks the new column. The existing "Entity read HTTP endpoints" and "Entitlement on entity routes" requirements are not restated, because `redesign-admin-data-pages` modifies them.
- `admin-ui`: new requirement for the minimal description display on the entity list and entity page. "Content management" is not restated, for the same reason.

## Impact

- **Code:**
  - ingestion: a new `describe.py` (description rule, front-matter whitelist), `markdown.py` (one front-matter parse shared with the title), `connectors/git.py` (`GitDocument` gains description, owner, front matter), `pipeline_runner.py` (chunk descriptions; front matter kept off chunk metadata), `cli.py` (`backfill-descriptions`);
  - pipeline: `storage/catalog.py` (insert, list, detail, lineage), `admin_routes.py`, `storage/schema.py` (`REQUIRED`);
  - shared: `packages/shared/src` and `opencg_shared/types.py` wire types;
  - admin UI: `EntityRow.tsx`, `EntityDetail.tsx` and their stories and tests;
  - `infra/postgres/init/095_entity_description.sql`; a `backfill-descriptions` Makefile target.
- **Data:** an existing stack applies `095_entity_description.sql` (readiness names it) and runs `make backfill-descriptions` once. No re-ingest, no re-embed, no Qdrant change. `content_hash` is unchanged.
- **Docs:** `docs/API.md` (entity fields), `docs/ARCHITECTURE.md` (the `description` column and init script list), `docs/OPERATIONS.md` (apply and backfill steps).
- **Benchmark:** none. No arm reads descriptions, front matter or `owner`.
- **Cost:** no model calls.
