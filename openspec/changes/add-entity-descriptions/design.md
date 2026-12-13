## Context

An entity is a row of `opencg.entity`: a document (a parent, `parent_entity_id IS NULL`) or one of its chunks. The admin UI's entity list (`EntityRow`) shows title, source, classification, freshness and update time; the entity page (`EntityDetail`) adds the source URI, the metadata JSON, the lineage and the body. Nothing short says what an entity is about.

### What ingestion does today

- The git connector (`connectors/git.py`) builds one `GitDocument` per file: `title`, `body` (the whole file, front matter included), `content_hash` (SHA-256 of the file's bytes) and `metadata = {path, ext, size}`.
- For Markdown, `document_title()` parses the YAML front matter with `yaml.BaseLoader` (every scalar a string, so an impossible date can't raise) and reads only `title`; else the first `# ` heading; else the path. This is behind the `retrieval.basics.document_profile` switch from `improve-retrieval-basics`. `markdown.py` holds the shared front-matter splitter and the fence tracker.
- The runner (`pipeline_runner.py`) writes the parent row, chunks it (symbol chunks for code, paragraph chunks with a `heading_path` for text) and writes each chunk with `metadata = {**doc.metadata, **chunk.metadata, chunk_index}`.
- **Classification never comes from the document.** It is set per run (`--classification`, the folder in the demo seed). The front-matter `classification` key is ignored.
- `opencg.entity.owner` has existed since the thin MVP and has never been written ("exists but is unused in v0").
- `CatalogStore.insert_entity` always upserts on `(tenant, source, source_uri)` and overwrites title, body, metadata and owner; there is no skip-if-unchanged path, so a re-ingest rewrites every row.

### Survey of the dev stack (2026-12-10)

Read-only `SELECT`s against the shared dev stack, which holds the Juniper Bay corpus, the showcase packs and leftover smoke fixtures. Counts are live rows (`tombstoned_at IS NULL`) unless noted.

| Measure | Value |
|---|---|
| All entity rows (including 1,641 tombstoned) | 2,245 parents, 5,395 chunks |
| Live parents: corpus · demo packs · smoke fixtures | 1,524 · 32 · 48 (24 `.md`, 24 `.py`) |
| Corpus parents starting with `---` front matter | 1,524 of 1,524; all parse with `BaseLoader`; front matter median 692 characters, longest 1,060 |
| Corpus parents with a front-matter `summary` | 1,524 (100%); none has `description` |
| Corpus `summary` length | shortest 40, median 118, 95th percentile 178, longest 245; none over 300 |
| Demo-pack and smoke parents with front matter | 0 |
| Live chunks | 4,395 (corpus 4,275, demo 68, smoke 52); average body 1,456 characters; 2,833 have `heading_path` |

Front-matter keys across the corpus, all strings or flat lists of strings: `title`, `id`, `division`, `classification`, `doc_type`, `owner`, `version`, `effective`, `summary`, `related` (1,524 each); `systems` 1,416; `review` 1,308; `policies` 1,211; `refers_to` 912; `products` 498; `committees` 106. The longest scalar is 245 characters (`summary`); the longest list has 12 items. `related` and `refers_to` hold other documents' `id` slugs. `doc_type` has 27 values; the most common are `sop` 167, `unit-overview` 109, `procedure` 109, `system-overview` 102 and `calculation-methodology` 97.

Two things matter for the design:

- **Front-matter classification can be wrong on purpose.** The corpus's `misclass-hr` repository (19 documents, now tombstoned) declares `classification: confidential:hr` in front matter but is ingested as `internal`, to test the leak checker. A stored or displayed front-matter classification would contradict the authoritative column.
- **Demo-pack documents have a different shape:** a `# Title`, then a paragraph of `Owner:` / `Applies to:` / `Classification:` / `Version:` / `Effective:` lines, then a prose paragraph that says what the document is for.

A prototype of the paragraph rule (D3) and the clip (D5), run over the dumped bodies:

| Set | Gets a description | Notes |
|---|---|---|
| Corpus parents (front-matter `summary`) | 1,524 of 1,524 | used verbatim; none needs clipping |
| Demo-pack parents (first paragraph) | 32 of 32 | the label block is skipped; 19 of 32 paragraphs exceed 300 characters and are clipped at a sentence |
| Smoke `README.md` fixture (first paragraph) | 1 of 1 | |
| Smoke `context_tools.py` fixture (docstring) | 1 of 1 | "Small code fixture for deterministic Graphifyy extraction." |
| Corpus Markdown chunks (own first paragraph) | 3,839 of 4,275 (89.8%) | the rest open with a table or list and have no prose paragraph; 24 come out under 40 characters |
| Demo and smoke Markdown chunks | 84 of 84 | median clipped length 225, longest 300 |

### Neighbouring work

- **`redesign-admin-data-pages`** (PR [#36](https://github.com/Intelliware/opencg/pull/36)) rebuilds the entity list and page, and is adding descriptions, document type, owner and "Concepts in this document" to its design. It modifies the `catalog-store` "Direct query" and "Admin list query" requirements and the `retrieval-pipeline` entity-route requirements, so this change adds requirements rather than restating those.
- **`add-document-links`** (Now) turns `related`, `refers_to` and Markdown links into confirmed graph edges. This change parses and stores the front-matter links; it does not resolve them.
- **`improve-retrieval-basics`** (in progress) owns the document title and the embedded text. This change reuses its front-matter splitter and leaves the title rule and the `document_profile` switch alone.
- **`add-supersession-aware-retrieval`** (Now) reads declared `superseded_by` metadata; the whitelist (D7) keeps `supersedes` and `superseded_by` so that item finds them in `metadata.front_matter`.

## Goals / Non-Goals

**Goals:**

- Every entity that has a sensible short description in its own text gets one, with no model call, the same result on every run, and no re-ingest.
- Document type, owner and declared links are available as structured fields, not only as raw front matter in the body.
- The fields reach the admin API under the entity's existing entitlement, and today's admin UI shows the description.
- An admin can correct a description, and the correction survives re-ingest.
- Retrieval, embeddings, fragments, MCP tools and every benchmark arm are untouched.

**Non-Goals:**

- Resolving declared links to entities or graph edges (`add-document-links`).
- The redesigned entity pages (`redesign-admin-data-pages`).
- Descriptions in retrieval, the keyword index, embeddings, fragments or MCP results.
- Generated summaries, ratings and a quality score (`add-document-understanding`).
- Reading metadata from prose label lines (`Owner: …`) in documents without front matter.

## Decisions

### D1. Deterministic descriptions, no model call

Descriptions come from the document's own text by a fixed rule. A summary written by the chat model is the alternative.

**Rationale:** the corpus already has an author-written `summary` on every document, the demo packs open with a purpose paragraph, and code has docstrings, so a rule covers every document the stack holds today. A rule is free, instant, reproducible (the backfill and a re-ingest give the same text), and can't state anything the document doesn't.

**Alternative rejected: a model-written summary.** About 1,600 parent calls to `gemma4:31b` on Ollama Cloud for the current stack (more with chunks), each needing token accounting (`opencg_tokens_total`, span attributes), the best-effort rule (an extractor error must not fail the ingest), and a re-run on every rule or prompt change. It would vary between runs, could paraphrase a confidential figure into a shorter, more quotable form, and would mostly duplicate summaries the authors already wrote. On 2026-12-11 the owner asked for exactly that, as a separate field: a model-written "understanding" of every document, which users rate. It is `add-document-understanding`, which keeps this field deterministic and adds its own beside it, so the author's summary and the model's reading can be compared (open question 3 is resolved that way).

### D2. Precedence

1. Front-matter `summary`, if it is a non-empty string.
2. Front-matter `description`, if it is a non-empty string.
3. For Markdown, `.txt` and `.rst`: the first prose paragraph (D3).
4. For code files (`is_code_path`) and configuration files with a comment syntax (`.yaml`, `.yml`, `.toml`, `.ini`, `.css`, `.scss`, `.sass`): the docstring or leading comment (D4).
5. Otherwise `null` (for example `.json` and `.html`).

`metadata.description_source` is set to `front_matter`, `first_paragraph`, `docstring` or `comment` whenever a description is set, and is absent when it is `null`. An admin's edit sets it to `edited` (D16). `metadata.description_derived` always holds the rule's text, whatever the source.

**Rationale:** `summary` is the corpus's convention; `description` is the common convention elsewhere (static-site generators, many docs tools). An author's own summary beats any extraction. Recording the source lets the backfill report coverage and lets a UI label the text honestly.

### D3. The prose-paragraph rule

After removing front matter (whether or not its YAML parses), split the text into paragraphs at blank lines, and take the first paragraph that is none of:

- a heading (`#`), or a setext underline;
- fenced code (tracked with the existing `FenceTracker`) or indented code (four spaces or a tab);
- a list item (`-`, `*`, `+`, `1.`), a table row (`|`), a blockquote (`>`) or HTML (`<`);
- a block where every line is a label line, `Label: value` or `**Label:** value` (the demo packs' header block, and status lines such as "**Reporting date:** September 2026. **Sponsor:** …");
- shorter than 40 characters once made plain (D5).

**Rationale:** the survey's two document shapes both work: corpus documents use the summary first, and every demo-pack document yields its purpose paragraph once the label block is skipped. The 40-character floor avoids one-word paragraphs such as "Draft." becoming a description.

**Alternatives:** the first sentence only (shorter, but often just "This procedure is for …" with the useful clause cut off); the first `N` characters of the body (includes headings and tables); the paragraph under the first heading only (misses documents that open with prose).

### D4. Code and configuration files

- **Python:** the module docstring (`ast.get_docstring`), else, when the text is a single top-level function or class (a symbol chunk), that symbol's docstring. Text that doesn't parse falls through to the comment rule.
- **Other code and configuration:** the first comment block at the top of the file, after a shebang and blank lines: consecutive `//`, `#` or `--` lines, or one `/* … */` block. A block containing `Copyright`, `SPDX-License-Identifier` or `Licensed under` is a licence header and is skipped in favour of the next block, if one follows directly.
- **Otherwise** `null`.

**Rationale:** docstrings and header comments are where code authors say what a file is for. Licence headers are the most common first comment and say nothing about the file.

### D5. Plain text, at most 300 characters

The chosen text is made plain: inline Markdown removed (emphasis markers, backticks, `[text](url)` becomes `text`, images dropped), YAML folded scalars joined, and all whitespace collapsed to single spaces, so a description is one line. Then it is clipped to at most 300 characters:

- if it fits, it is kept whole;
- else it is cut after the last sentence end (`.`, `?` or `!` followed by a space) within the first 300 characters, if that keeps at least 120 characters;
- else it is cut at the last word boundary before 299 characters and ends with `…`.

**Rationale:** 300 characters is two or three lines in a list, longer than every corpus summary (longest 245), and enough for the demo packs' purpose sentences. A cut at a sentence reads as finished text. One cap for every entity keeps the rule simple; the API never returns more than 300 characters per description.

### D6. Chunks describe themselves

A chunk's description is derived from the chunk's own text by D3–D5 (D4 for code chunks), never from front matter, since front matter belongs to the document. A chunk with no prose paragraph has `null`. The entity page reaches the document's description through `lineage.parent.description`, and each chunk's place in the document through `metadata.heading_path`.

**Rationale:** the owner wants to see how entities relate. On a document's page, a list of its chunks with their own first sentences shows what each section says; copying the parent's description onto every chunk would show the same sentence 3, 10 or 40 times. 89.8% of corpus chunks get one (survey).

**Alternatives rejected:**

- *The parent's description on every chunk:* repeats the same text, says nothing about the chunk, and the parent is already one join away.
- *The parent's description plus the heading path:* the heading path is already stored and shown in metadata, so this adds a concatenation, not information.

### D7. Parsed front matter, whitelisted and capped

The front matter is parsed once per document with `yaml.BaseLoader` (the loader `document_title()` already uses), and parent rows store `metadata.front_matter`, a JSON object holding only these keys when present:

`id`, `doc_type`, `division`, `version`, `effective`, `review`, `related`, `refers_to`, `supersedes`, `superseded_by`, `policies`, `systems`, `products`, `committees`.

- A value must be a string of at most 200 characters, or a flat list of at most 50 such strings; anything else (maps, nested lists, longer values) is dropped key by key.
- If the serialised object exceeds 4 KB, keys are dropped from the end of the whitelist until it fits.
- Keys stored elsewhere are not repeated: `title` is the title, `summary` and `description` feed the description, `owner` goes to the `owner` column (D8).
- **`classification` is never stored.** The entity's `classification` column, set by the run, is the only classification. The `misclass-hr` set shows front matter can disagree with it on purpose; a second, wrong label beside the real one invites someone to trust it.
- Front matter that doesn't parse, or isn't a mapping, stores nothing; the description falls through to D3.
- Chunks do not get `metadata.front_matter`. Today chunk metadata copies the parent's; the runner leaves this key out, so chunk metadata gains only `description_source`.

**Rationale:** the whitelist matches the corpus's keys plus the supersession keys a neighbouring item needs, and caps keep an arbitrary repository from putting megabytes into `metadata`. The corpus's largest front matter is 1,060 characters, so nothing in the survey is dropped.

**Alternatives:** store the whole front matter (unbounded, and stores `classification`); store nothing and parse on read in the API (repeats the YAML parse on every list page and puts ingestion logic in the pipeline).

### D8. The front-matter owner fills the `owner` column

A string `owner` from front matter (at most 200 characters) is written to `opencg.entity.owner` on the document and on each of its chunks, the way classification is. Without one, `owner` stays `null`.

**Rationale:** the column was designed for this (the original catalogue spec filters by `owner`), has never been written, and no policy or query reads it. One home per fact: `owner` is not also kept in `metadata.front_matter`. Chunks carry it so any row answers "who owns this" without a join, as with classification.

**Alternative:** `metadata.front_matter.owner` only. Rejected: it leaves a purpose-built column empty and makes a future owner filter a JSON expression.

### D9. A `description` column, added by `096_entity_description.sql`

```sql
ALTER TABLE opencg.entity ADD COLUMN IF NOT EXISTS description TEXT;
```

- Nullable, no default, no index: nothing searches or sorts by it in this change.
- The file is re-runnable and is applied to existing volumes with `make db-apply SQL=096_entity_description.sql`. Numbers 085, 095, 100, 105 and 110 are taken by in-flight branches (`add-graph-entitlement`, `add-supersession-aware-retrieval`, `add-domain-ontology`, `add-audit-search`, `add-connector-framework`), so this is 096; `add-document-understanding` takes 097.
- `storage/schema.py` adds `("opencg", "entity", "description") → "096_entity_description.sql"` to `REQUIRED`, so both services' `/readyz` name the script when it is missing. Ingestion writes the column, so it must not report ready without it.

**Rationale:** a column is selected by the admin list query directly, typed, visible in the schema, and easy to add to the keyword index later if a benchmark row justifies it.

**Alternative:** `metadata.description`. Rejected: it hides a first-class field in a JSON blob, and the list query would extract it per row.

### D10. `content_hash` is unchanged

`content_hash` stays the SHA-256 of the file's bytes. The description, front matter and owner are a pure function of the body and path, so they add nothing a hash of the body doesn't already cover.

- A re-ingest always upserts, so it rewrites the description with the current rule.
- If the rule changes later, `make backfill-descriptions` brings stored rows up to date; no hash needs to change to force it.
- If ingestion later skips unchanged files by hash, a rule change still needs the backfill, which `docs/OPERATIONS.md` says.

**Alternative rejected:** hash body and description together. It would make an unchanged file look changed after a rule change, and future change detection would then re-embed files whose text didn't change.

### D11. Backfill from stored bodies

`python -m opencg_ingestion.cli backfill-descriptions [--dry-run] [--batch-size 500]`, run as `make backfill-descriptions` (`DRY_RUN=1` for a dry run) in the ingestion container:

- It refuses to start, naming the script, when the `description` column is missing.
- It reads every row of the tenant, tombstoned ones included (the entity page shows them), in keyset batches by `entity_id`: `entity_id`, `parent_entity_id`, `body`, `metadata`.
- Parents: compute description, `description_source`, `front_matter` and owner with the same functions ingestion uses. Chunks: description and `description_source` from the chunk body, using the parent's `path` and `ext`, which chunk metadata already holds; owner from the parent row.
- On a row whose `description_source` is `edited`, it updates `description_derived` and leaves `description` and `description_source` alone (D16).
- It updates a row only when `description`, `owner` or those metadata keys differ (`IS DISTINCT FROM`), with one `UPDATE` per changed row, and touches nothing else: not `updated_at`, `content_hash`, `title`, `body`, `classification` or `tombstoned_at`. Other metadata keys are kept as they are.
- It prints rows read, rows changed, and counts by `description_source` (and `null`). `--dry-run` prints the counts and writes nothing.
- A second run changes 0 rows.

**Rationale:** it uses the ingestion code itself, so a backfilled row matches a re-ingested one exactly. At the dev stack's size (about 7,600 rows) it takes seconds.

**Alternatives:** re-ingest every source (12–14 minutes for the corpus, re-embeds every chunk, and re-runs the model-based graph extractor at a token cost); a SQL-only backfill (the paragraph, docstring and clip rules can't be written reliably in SQL); a Postgres trigger (puts the rule in two languages).

### D12. API fields under the entity's entitlement

- `EntityListItem` gains `description: str | None`, `owner: str | None` and `doc_type: str | None`; `Entity` inherits them. The list query selects `description`, `owner` and `metadata->'front_matter'->>'doc_type' AS doc_type`, adding columns to the existing indexed query and no body scan.
- `EntityRef` (lineage parent and children) gains `description: str | None`.
- `GET /entities/{id}` already returns `metadata`, so `front_matter` and `description_source` arrive with it.
- No new route, no new action in `ROUTE_ACTIONS`, no OPA change. The fields are columns of the row OPA already decides on: a row the caller may not see is not listed and its detail is a 404, so its description is never returned. Lineage children are chunks of the same document and share its classification; the lineage parent is returned only on a row the caller may see.
- The wire types change in `packages/shared/src` and `opencg_shared/types.py` together, as optional fields, so older clients keep working.

**Rationale:** a description is derived from the body, so it is never more sensitive than the body, and the body already follows the entity's entitlement. Showing it to anyone who can see the entity is exactly as safe as showing the body.

### D13. A minimal display on today's admin UI

- **List:** `EntityRow` shows the description as one muted, truncated line under the title (full text in the `title` tooltip), and nothing extra when it is `null`.
- **Entity page:** `EntityDetail` shows a Description row, plus Document type and Owner rows when present, above the metadata JSON; the lineage parent and children show their descriptions as a muted second line.
- Each changed component keeps its story, with new story states for "with description" and "without description", and its unit test.

**Rationale:** the API change alone would be invisible to the owner who asked for it, and the redesign (PR [#19](https://github.com/Intelliware/opencg/pull/19), then PR [#36](https://github.com/Intelliware/opencg/pull/36)) may take a while to land. The display is a few lines in two components that the redesign replaces wholesale, so there is little to throw away.

**Alternative:** API only, leaving all display to `redesign-admin-data-pages`. Rejected for the reason above; if #36 lands first, these tasks fold into it and are dropped here.

### D14. Retrieval and MCP stay unchanged

The description is not added to `search_tsv`, the embedded text, the Qdrant payload, retrieval fragments, the audit row or any MCP tool result. A unit test asserts the embedded text and payload for a document with front matter are byte-for-byte what they were.

**Rationale:** each of those changes what the benchmark arms see, so under the Now programme each needs its own benchmark row and keep decision. Likely follow-ups, not roadmap items yet: descriptions in fragment headers, descriptions in the keyword index, and a `get_entity` MCP tool that returns description and front matter (its tool is still "not implemented").

### D15. Description work never fails an ingest

Deriving a description or parsing front matter is wrapped per entity: an exception leaves `description` `null`, stores no `front_matter`, logs a warning with the source URI, and the ingest continues. No metric is added: there is no model call, so the token and extractor-error rules don't apply, and the backfill's counts by source are the coverage report.

### D16. Editable descriptions

The owner asked for descriptions to be "saved and editable in this view". The derived text is a good default, not the last word: a first paragraph can be a disclaimer, and a summary can be stale.

- **Route:** `PATCH /entities/{entity_id}` with `{"description": "<text>"}` or `{"description": null}`. Text is trimmed, must be 1 to 300 characters with no newline, and is stored as given (no Markdown). `null` resets to the derived text. Any other key is a 422 `invalid_arguments`.
- **Authorisation:** new action `entity.edit` in `ROUTE_ACTIONS`, granted to `admin` in `infra/opa/data/opencg.json`, with an `admin_test.rego` case. The entity must also pass the caller's entitlement; a hidden entity is a 404, as on reads. A tombstoned entity is a 409 `tombstoned`.
- **Storage:** the edit sets `description`, and `metadata.description_source = 'edited'`, `description_edited_by` (principal ID) and `description_edited_at`. Ingest and backfill always store the rule's text in `metadata.description_derived`; while the source is `edited` they leave `description` alone. A reset copies `description_derived` back and restores its source, so it needs no re-ingest and no ingestion code in the pipeline.
- **Edit log:** `096_entity_description.sql` also creates `opencg.entity_edit_log` (`edit_id`, `tenant`, `entity_id`, `field`, `old_value`, `new_value`, `principal_id`, `correlation_id`, `created_at`), append-only by trigger like the audit tables. The row and the entity update share one transaction.
- **Chunks:** editable like documents, through the same route; the UI offers it on documents only, since chunk descriptions are mostly read in lineage lists.
- **Concurrency:** last write wins. The edit log keeps every earlier value, so a lost edit can be recovered; optimistic locking is left out for one field edited by admins.
- **Admin UI:** the entity page's Description row gets an Edit button for admins (hidden from readers by the existing session role check). It becomes a text area with a 300-character counter, Save, Cancel, and "Reset to the document's own text" when the source is `edited`. Writes use `adminWrite()` from `surface-admin-write-errors`. The row notes "Edited by <principal> on <date>" when edited. The concept panel's source documents section in #35 calls the same proxy route.

**Rationale:** admins already tombstone entities and edit concept descriptions in the graph; this is the same kind of curation, on the same role, with the same audit discipline.

**Alternatives:** an override table keyed by entity (one more join on every list read); letting readers edit (the description is shown to everyone who can see the entity, so it is curation, not feedback; ratings in `add-document-understanding` are the reader's voice).

## Risks / Trade-offs

- **[A first paragraph can be a poor description]** (a disclaimer, a "Draft" note, a greeting) → the 40-character floor and label-block skip remove the common cases; authors can always add a `summary`; the backfill's counts by source show how many come from paragraphs.
- **[A description repeats confidential text]** → it is part of the body and follows the entity's entitlement (D12). It is shown only where the body could be.
- **[Front-matter owner or type is stale or wrong]** → shown as declared metadata, never used for access decisions. Classification, which matters for access, is excluded (D7).
- **[Chunk metadata copies parent metadata]** → if the runner forgot to drop `front_matter`, every chunk row would grow by up to 4 KB; a unit test asserts chunk metadata has no `front_matter` key.
- **[Conflicts with `redesign-admin-data-pages`]** → this change adds requirements and new optional fields only; the UI edits are small and the redesign replaces those components. Whichever lands second rebases.
- **[Conflict with `improve-retrieval-basics` in `git.py` and `markdown.py`]** → this change adds a shared parse function and calls it from `document_title()` without changing its result; that change's title tests must still pass.
- **[An edited description goes stale when the document changes]** → re-ingest keeps the edit but refreshes `description_derived`; the entity page shows the derived text beside an edited one when they differ, so an admin can reset it.
- **[The rule drifts after the backfill]** → backfill is idempotent and cheap; OPERATIONS says to rerun it after upgrading.

## Migration Plan

1. Deploy the new pipeline and ingestion images. On an existing volume, both services' `/readyz` report `503` naming `096_entity_description.sql`.
2. Apply it: `make db-apply SQL=096_entity_description.sql`. Readiness turns green.
3. Run `make backfill-descriptions DRY_RUN=1` to see the counts, then `make backfill-descriptions`.
4. Run it again and confirm it reports 0 rows changed.
5. New volumes get the column from the init script; new ingests write descriptions directly.

**Rollback:** the old images ignore the column and the extra metadata keys; `owner` was unused. The column can stay, or be dropped with `ALTER TABLE opencg.entity DROP COLUMN description`.

## How this change is judged

Measured on the dev stack after the backfill, with SQL recorded in the PR:

- At least 95% of live corpus parents have `description_source = 'front_matter'` and a description equal to their front-matter `summary` (the survey predicts 100%).
- All 32 demo-pack parents have a description from `first_paragraph`, none of them starting with `Owner:`.
- At least 85% of live corpus chunks have a description (the survey predicts 89.8%).
- No description is longer than 300 characters or contains a newline.
- No row's `metadata.front_matter` has a `classification`, `title`, `summary` or `owner` key, and no chunk row has `front_matter`.
- A second backfill run reports 0 rows changed.
- `content_hash`, `updated_at`, `body`, `title` and `classification` of every row are unchanged by the backfill (compared with a snapshot taken before it).
- Smoke passes; the smoke Markdown and Python fixtures each get a description; a `reader` gets a 404 for a confidential entity's detail, so its description is not returned.

## Open Questions

1. **Demo-pack front matter.** The 32 demo-pack files get descriptions but no document type or owner, because they have no front matter and D7 doesn't read prose label lines. Adding front matter to them would make the demo show type and owner. That edits the packs owned by `add-showcase-seed-packs`; proposed as a small follow-up there, not here.
2. **Chunks without prose.** 10% of corpus chunks open with a table or list and get `null`. Should they fall back to their last `heading_path` segment (for example "Fee schedule")? Left out: the heading path is already shown, and a heading is a label, not a description.
3. ~~**Model-written summaries as a fallback**~~ Resolved 2026-12-11: `add-document-understanding`. Original question: for documents where the rule gives `null`, behind a switch with token accounting. Not needed for any document in the stack today; revisit if a real connector (SharePoint, Confluence) brings documents with no summary and no prose lead.
4. **Descriptions in retrieval.** Adding them to fragment headers or the keyword index might help answers; that is a benchmark question for a later item (D14).
