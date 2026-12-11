## ADDED Requirements

### Requirement: Entity description precedence

Ingestion SHALL set each document's `description`, with no model call, from the first of: front-matter `summary`; front-matter `description`; for Markdown, `.txt` and `.rst`, the first prose paragraph; for code and configuration files, the docstring or leading comment. Otherwise it MUST be null. `metadata.description_source` MUST record `front_matter`, `first_paragraph`, `docstring` or `comment`, and be absent when null.

#### Scenario: Front-matter summary wins

- **WHEN** a Markdown file has front matter with `summary: "How employees report suspected wrongdoing in confidence."` and a prose paragraph after its heading
- **THEN** the document's `description` is `How employees report suspected wrongdoing in confidence.`
- **AND** `metadata.description_source` is `front_matter`

#### Scenario: Description key used when there is no summary

- **WHEN** a Markdown file's front matter has `description: "Runbook for wire repairs."` and no `summary`
- **THEN** the document's `description` is `Runbook for wire repairs.`

#### Scenario: No source gives null

- **WHEN** a `.json` file is ingested
- **THEN** its `description` is null
- **AND** its metadata has no `description_source` key

### Requirement: First prose paragraph

The first prose paragraph SHALL be the first blank-line-separated paragraph after any front matter that is not a heading, fenced or indented code, a list, a table, a blockquote or HTML, and is at least 40 characters once made plain. A paragraph whose every line is a `Label: value` or `**Label:** value` line MUST be skipped. Front matter MUST be skipped even when its YAML does not parse.

#### Scenario: Label block skipped

- **WHEN** a Markdown file has no front matter and reads `# Sanctions Screening Tuning`, then the lines `Owner: Head of Compliance Systems` and `Version: 3.1`, then a paragraph starting `This document records the match-score thresholds`
- **THEN** its `description` starts with `This document records the match-score thresholds`
- **AND** `metadata.description_source` is `first_paragraph`

#### Scenario: Short and structural paragraphs skipped

- **WHEN** a Markdown file's body is a heading, the paragraph `Draft.`, a table, a fenced code block, then a 90-character prose paragraph
- **THEN** its `description` is that prose paragraph

#### Scenario: Unparseable front matter

- **WHEN** a Markdown file's front matter is invalid YAML and a prose paragraph follows it
- **THEN** its `description` is that paragraph, not any text from the front matter

### Requirement: Code and configuration descriptions

For Python, the description SHALL be the module docstring, else the docstring of the text's single top-level function or class. For other code and configuration files with a comment syntax, it SHALL be the first comment block at the top (consecutive `//`, `#` or `--` lines, or one `/* */` block) after any shebang. A block containing `Copyright`, `SPDX-License-Identifier` or `Licensed under` MUST be skipped.

#### Scenario: Python module docstring

- **WHEN** a Python file starts with the docstring `"""Small code fixture for deterministic Graphifyy extraction."""`
- **THEN** its `description` is `Small code fixture for deterministic Graphifyy extraction.`
- **AND** `metadata.description_source` is `docstring`

#### Scenario: Licence header skipped

- **WHEN** a TypeScript file starts with a `/* Copyright … Licensed under … */` block followed directly by `// Retries pipeline calls with backoff.`
- **THEN** its `description` is `Retries pipeline calls with backoff.`
- **AND** `metadata.description_source` is `comment`

### Requirement: Description is plain and at most 300 characters

A description SHALL be one line of plain text: inline Markdown removed (emphasis, backticks, link targets, images) and whitespace collapsed. It MUST be at most 300 characters. Longer text MUST be cut after the last sentence end within 300 characters when that keeps at least 120 characters, else at the last word boundary, ending with `…`.

#### Scenario: Clipped at a sentence

- **WHEN** the chosen paragraph is 460 characters with sentence ends at characters 150 and 280
- **THEN** the description is the first 280 characters, ending with the second sentence's full stop

#### Scenario: Inline Markdown removed

- **WHEN** the chosen paragraph is `It applies the *AML Programme Summary* to [payment flows](flows.md).`
- **THEN** the description is `It applies the AML Programme Summary to payment flows.`

### Requirement: Chunk descriptions

Each chunk SHALL get a description derived from its own text by the first-paragraph rule (text chunks) or the code rule (code chunks), with the same 300-character limit. A chunk's description MUST NOT come from front matter or from its parent's description, and is null when its text yields none.

#### Scenario: Chunk with prose

- **WHEN** a Markdown chunk under heading path `Runbook > Escalation` starts with a prose paragraph
- **THEN** the chunk's `description` is that paragraph, made plain and clipped

#### Scenario: Chunk that is only a table

- **WHEN** a Markdown chunk contains only a heading and a table
- **THEN** the chunk's `description` is null

### Requirement: Parsed front matter in metadata

Ingestion SHALL store, on document rows only, `metadata.front_matter` with these front-matter keys when present: `id`, `doc_type`, `division`, `version`, `effective`, `review`, `related`, `refers_to`, `supersedes`, `superseded_by`, `policies`, `systems`, `products`, `committees`. Each value MUST be a string of at most 200 characters or a flat list of at most 50 such strings; others are dropped. The object MUST be at most 4 KB.

#### Scenario: Corpus front matter

- **WHEN** a document's front matter has `doc_type: policy`, `version: "2.0"`, `effective: 2026-04-01` and `related: [a, b]`
- **THEN** `metadata.front_matter` is `{"doc_type": "policy", "version": "2.0", "effective": "2026-04-01", "related": ["a", "b"]}`

#### Scenario: Unknown and nested keys dropped

- **WHEN** a document's front matter has `audience: staff` and `approvals: {cfo: yes}`
- **THEN** `metadata.front_matter` has neither key

#### Scenario: Chunks carry no front matter

- **WHEN** a document with front matter is chunked
- **THEN** no chunk row's metadata has a `front_matter` key

### Requirement: Front-matter classification is never used

Ingestion MUST NOT store front-matter `classification` in metadata or use it for the entity's classification; the run's classification SHALL remain the only one. `metadata.front_matter` MUST NOT contain `title`, `summary`, `description` or `owner`, which are stored in their own fields.

#### Scenario: Declared classification differs from the run

- **WHEN** a document declaring `classification: confidential:hr` in front matter is ingested with `--classification internal`
- **THEN** the entity's `classification` is `internal`
- **AND** `metadata.front_matter` has no `classification` key

### Requirement: Front-matter owner

When a document's front matter has a string `owner` of at most 200 characters, ingestion SHALL write it to the entity's `owner` column on the document row and on each of its chunk rows. Otherwise `owner` MUST be null.

#### Scenario: Owner on document and chunks

- **WHEN** a document with front matter `owner: "Chief Human Resources Officer"` is ingested into three chunks
- **THEN** the document row and all three chunk rows have `owner = 'Chief Human Resources Officer'`

### Requirement: Description work never fails an ingest

An error while deriving a description or parsing front matter MUST NOT fail the ingest. The affected entity SHALL get a null description and no `metadata.front_matter`, ingestion SHALL log a warning with its source URI, and the run SHALL continue.

#### Scenario: Derivation error

- **WHEN** the description function raises for one file in a run of ten
- **THEN** that file's entity has a null `description`
- **AND** the run succeeds with ten documents

### Requirement: Description backfill subcommand

The ingestion CLI SHALL provide `backfill-descriptions [--dry-run]`, exposed as `make backfill-descriptions`, which recomputes description, `description_source`, `front_matter` and owner from each stored row's `body`, tombstoned rows included. It MUST update only rows whose values differ, MUST NOT change any other column, and SHALL print rows read, rows changed and counts by source.

#### Scenario: Backfill is idempotent

- **WHEN** `make backfill-descriptions` runs twice on the same catalogue
- **THEN** the second run reports 0 rows changed

#### Scenario: Backfill leaves other columns alone

- **WHEN** the backfill updates a row's description
- **THEN** that row's `updated_at`, `content_hash`, `body`, `title`, `classification` and `tombstoned_at` are unchanged

#### Scenario: Missing column

- **WHEN** the backfill runs before `095_entity_description.sql` is applied
- **THEN** it exits non-zero naming `095_entity_description.sql` and writes nothing

#### Scenario: Dry run

- **WHEN** the backfill runs with `--dry-run`
- **THEN** it prints the counts and writes no row

### Requirement: Retrieval inputs unchanged by descriptions

Descriptions, `metadata.front_matter` and `owner` MUST NOT change the embedded text, the Qdrant payload, the keyword-search column or `content_hash`, which SHALL remain the SHA-256 of the file's bytes.

#### Scenario: Same embedded text and hash

- **WHEN** a Markdown file with front matter is ingested before and after this change
- **THEN** each chunk's embedded text and Qdrant payload are byte-for-byte identical
- **AND** the document's `content_hash` is identical
