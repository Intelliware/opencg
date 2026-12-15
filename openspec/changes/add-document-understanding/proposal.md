Roadmap item: [`add-document-understanding`](../../../ROADMAP.md#add-document-understanding)

## Why

Roadmap item `add-document-understanding` (Now band), from the owner's request of 2026-12-11:

> Not all documents will have an existing summary — instead the "understanding" (limited to 100 words) from the document on the entity definition should be captured in this view, with the ability for a user to rank the understanding, which should in turn score the document source itself for a quality score that should be captured.

`add-entity-descriptions` (PR [#37](https://github.com/Intelliware/opencg/pull/37)) gives every entity a short, deterministic description: the author's `summary`, else a first paragraph or docstring. That covers the corpus and the demo packs today, but a real connector (SharePoint, Confluence, a wiki) brings documents with no summary and no useful lead paragraph. Even where a summary exists, it says what the author meant to write, not what a reader, or a model, actually takes from the document.

An **understanding** is the second view: a model's reading of the whole document, in at most 100 words. When readers rate it, the rating says two things at once:

- whether openCG has understood the document, which matters because retrieval, graph extraction and answers all rest on that same reading;
- whether the document is clear enough to be understood. A document the model keeps misreading is usually ambiguous, out of date or badly structured. That is the document's **quality score**.

### Why Now

Like `add-entity-descriptions` and the admin redesign items, this sits in Now but outside the benchmark programme. It changes no retrieval, embedding, fragment or MCP behaviour, so no benchmark arm sees it. It is Now because the owner is shaping the admin UI's concept and entity views around it (PRs [#35](https://github.com/Intelliware/opencg/pull/35) and [#36](https://github.com/Intelliware/opencg/pull/36)), and because quality scores collected now become ranking evidence that a later benchmark row can test.

## What Changes

- **An understanding on every document.** After a document's chunks are written, ingestion asks the configured chat model (`providers.chat`, `gemma4:31b` by default) for at most 100 words saying what the document is, what it covers, who it is for and which other documents or systems it depends on. Only parent documents get one; chunks don't.
  - The prompt carries the title, the whitelisted front matter from `add-entity-descriptions` and the body up to a token budget (default 6,000 input tokens), and asks for JSON.
  - Output over 100 words is cut at the last sentence end within 100 words, or at word 100 with an ellipsis.
  - It is regenerated only when the document's `content_hash`, the model or the prompt version changes.
  - Best-effort, like the graph extractor: a timeout, provider error or unparseable reply leaves the previous understanding (or none), increments `opencg_understanding_errors_total{reason}`, logs, and never fails the ingest.
  - Every call is token-accounted under the stage `understand`: span attributes and `opencg_tokens_total`.
  - Switched by `ingestion.understanding.enabled` (default on), and skipped when no chat endpoint is configured.
- **Backfill without re-ingest:** `make backfill-understanding` (an ingestion CLI subcommand, `LIMIT=`, `FORCE=1`, `DRY_RUN=1`) generates understandings for stored documents from their stored bodies, in batches, resumable, and prints tokens and cost so far.
- **Ratings.** Any user who can see a document can rate its understanding from 1 to 5, with an optional comment of up to 500 characters, through `POST /entities/{id}/understanding/rating` (new action `entity.rate`, roles `reader` and `admin`). A user has one current rating per understanding; rating again replaces it. Every rating is kept in a new append-only `opencg.understanding_rating` table, tied to the exact understanding text it judged.
- **Document quality score.** Each rating recomputes the document's quality score in the same transaction: the mean of every rater's current score on the current understanding, from 1.0 to 5.0, stored on the entity with the rating count. It is `null` until the first rating, and shown as provisional below three ratings. When the understanding is regenerated, the score restarts from the new text's ratings; the old ratings stay in the table as history.
- **Storage:** a new idempotent init script `097_document_understanding.sql` adds `understanding`, `understanding_meta`, `quality_score` and `quality_rating_count` to `opencg.entity`, and creates `opencg.understanding_rating` with its append-only trigger. `/readyz` checks both.
- **API:** `GET /entities/{id}` gains `understanding`, `understanding_meta` (model, prompt version, generated at), `quality_score`, `quality_rating_count` and the caller's own `my_rating`. `GET /entities` items gain `quality_score` and `quality_rating_count`, and the list can be sorted by quality. All follow the entity's existing entitlement.
- **Admin UI:**
  - The entity page gets an Understanding section under the description: the text, "Written by <model> on <date>", a 1-to-5 rating control with an optional comment, the caller's current rating, and the quality score with its count.
  - The entity list shows the quality score as a small badge, and can sort by it.
  - The concept panel's source documents (PR #35) show each document's quality score, and the understanding with its rating control under the first one.

### Not in this change

- **Ratings in ranking.** The quality score is not read by retrieval, reranking, the graph or MCP. Using it is a benchmark question: `add-usage-feedback` already owns "make it available to ranking", and its Scope gains the quality score as one of its signals.
- **Editing the understanding.** It is the model's reading, so a user corrects the description (`add-entity-descriptions`) and rates the understanding, but doesn't rewrite it. An admin can force a regeneration with the backfill's `FORCE=1`; a button for it is an open question.
- **A quality score per source.** The owner's "document source" is read here as the document itself. A roll-up per ingestion source (a repository, a site) is a simple average on top and is an open question.
- **Understandings of chunks.** Chunks are read in their document's context; a per-chunk call would multiply the cost by about four.

## Roadmap edits in this pull request

- **New item** `add-document-understanding` in Now, after `add-entity-descriptions`, status `proposed`, owner `emphilip`, Size M, depending on `add-entity-descriptions`.
- **`add-usage-feedback` Scope** gains: "Document quality scores from `add-document-understanding` are one of the signals."

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ingestion`: new requirements for generating the understanding, its limits and regeneration rule, best-effort behaviour and token accounting, and the backfill subcommand.
- `catalog-store`: new requirements for the understanding and quality columns, the rating table and their init script.
- `retrieval-pipeline`: new requirements for the rating route and the `entity.rate` action, the new fields on entity reads, the quality sort, and readiness.
- `admin-ui`: new requirements for the Understanding section, the rating control, the quality badge and sort.

## Impact

- **Code:**
  - ingestion: a new `understand.py` (prompt, call, word limit), `pipeline_runner.py` (the post-document hook), `cli.py` (`backfill-understanding`);
  - pipeline: `storage/catalog.py` (columns, rating insert and score update), `admin_routes.py` (the rating route, fields, sort), `security.py` (`ROUTE_ACTIONS`), `storage/schema.py` (`REQUIRED`);
  - policy: `infra/opa/data/opencg.json` (`entity.rate` for `reader` and `admin`) and `admin_test.rego`;
  - shared: wire types in `packages/shared` and `opencg_shared/types.py`; `opencg_shared/config.py` and `opencg.yaml` (`ingestion.understanding`); `opencg_shared/metrics.py` (`opencg_understanding_errors_total`, `opencg_understanding_ratings_total`);
  - admin UI: new `UnderstandingCard` and `RatingControl` components with stories, `EntityDetail`, `EntityRow`, the list sort, and a proxy route;
  - `infra/postgres/init/097_document_understanding.sql`; a `backfill-understanding` Makefile target.
- **Data:** an existing stack applies `097_document_understanding.sql` and runs `make backfill-understanding` once. No re-ingest, no re-embed.
- **Cost:** one chat call per document per content change. For the dev stack (about 1,556 parent documents) the first backfill is on the order of a few million tokens on `gemma4:31b`; `make backfill-understanding DRY_RUN=1` estimates it from stored body sizes before any call, and the backfill reports actual tokens and cost as it runs. Re-ingesting an unchanged document costs nothing.
- **Confidentiality:** the call sends the document body to the configured chat provider, as the graph extractor already does for every chunk. The understanding is stored on the entity and follows its entitlement, as the body does. `docs/OPERATIONS.md` says so, and says how to turn it off.
- **Docs:** `docs/API.md`, `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md` (applying, backfilling, cost, turning it off), README feature status.
- **Benchmark:** none. No arm reads understandings or quality scores.
