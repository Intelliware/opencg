## ADDED Requirements

### Requirement: Embedded document text

When `retrieval.basics.document_profile` is on, ingestion SHALL embed each text chunk as `embeddings.profile.document_prefix` followed by `embeddings.profile.document_template`, filled with the document title, the chunk's heading path and the chunk text. It SHALL leave out template lines whose fields all come out empty, and blank lines before any text, and keep literal lines. The catalogue `body` and the Qdrant payload `text` MUST remain the raw chunk text.

#### Scenario: Chunk with a title and headings

- **WHEN** a chunk of a document titled "Learning and Development: Unit Overview" starts under the headings `Learning and Development: Unit Overview > Services`, with profile `nomic-v1`
- **THEN** the embedded input begins with `search_document: Learning and Development: Unit Overview`, followed by the heading path line and the chunk text
- **AND** the stored body and payload text equal the chunk text alone
- **AND** the payload's `embed_profile` is `nomic-v1`

#### Scenario: Chunk with no headings

- **WHEN** a chunk has no heading path
- **THEN** the embedded input contains the prefix, the title and the chunk text, with no empty heading line

#### Scenario: Literal template text

- **WHEN** the template is `Passage:` on one line and `{text}` on the next
- **THEN** the embedded input contains `Passage:` followed by the chunk text

### Requirement: Embedding profile recorded on every point

When `retrieval.basics.document_profile` is on, every point's payload MUST carry `embed_profile` set to `embeddings.profile.name`, and `embed_profile_fingerprint` set to a hash of the document prefix and template.

#### Scenario: Profile and fingerprint in the payload

- **WHEN** a chunk is ingested with profile `nomic-v1`
- **THEN** the payload's `embed_profile` is `nomic-v1`
- **AND** its `embed_profile_fingerprint` changes when the document prefix or template changes, and not otherwise

### Requirement: Document template fields

The document template MUST use only the fields `{title}`, `{heading_path}` and `{text}`, each without a conversion or format spec, and MUST contain `{text}`. The configuration loader MUST reject any other template, so ingestion never starts with it.

#### Scenario: Unknown template field

- **WHEN** the template contains `{section}`
- **THEN** the configuration fails to load, naming the unknown field
- **AND** no ingest starts

#### Scenario: Template field with a conversion or format spec

- **WHEN** the template contains `{text!x}`, `{text:d}`, `{text:.0}` or `{text:{missing}}`
- **THEN** the configuration fails to load, naming the field
- **AND** no ingest starts

### Requirement: Markdown heading path on text chunks

The text chunker SHALL record, for each chunk of a Markdown file, the path of Markdown ATX headings (levels 1 to 4) in force at the chunk's start, joined with ` > `, in the chunk's `heading_path` metadata. Code chunks, including text chunks of a code file, and chunks of other text files MUST NOT get a heading path.

#### Scenario: Nested headings

- **WHEN** a chunk starts in a section under `# Policy`, `## Limits` and `### Wire transfers`
- **THEN** its `heading_path` is `Policy > Limits > Wire transfers`

#### Scenario: A heading resets its level

- **WHEN** a `## Exceptions` heading follows `### Wire transfers` under `## Limits`
- **THEN** a chunk starting after it has `heading_path` `Policy > Exceptions`

#### Scenario: Comments in code and configuration files

- **WHEN** a Python or YAML file contains a line starting with `# `
- **THEN** none of its chunks has a heading path

### Requirement: Heading path through code fences and long paragraphs

The heading tracker MUST ignore headings inside fenced code blocks and YAML front matter. A fence MUST close only on a fence of the same character that is at least as long, with nothing after it. When a paragraph longer than the chunk size is sliced, each slice MUST take the path in force at its own start.

#### Scenario: Heading-like line in a code block

- **WHEN** a fenced code block contains a line starting with `# `
- **THEN** the heading path is unchanged by it

#### Scenario: A longer fence holds a shorter one

- **WHEN** a four-backtick fence contains a three-backtick fence and, after it, a line starting with `## `
- **THEN** the heading path is unchanged by that line

#### Scenario: Heading inside a sliced paragraph

- **WHEN** a paragraph longer than the chunk size contains a `## Exceptions` line under `# Policy`
- **THEN** a slice starting after that line has `heading_path` `Policy > Exceptions`

### Requirement: Document title from content

When `retrieval.basics.document_profile` is on, the git connector SHALL set a Markdown document's title to its YAML front-matter `title`, or else its first level-1 heading, or else its relative path. Front matter MUST be recognised with LF or CRLF line endings, and front matter that does not parse MUST NOT stop the ingest. When the switch is off, every document's title SHALL be its relative path. Chunk titles SHALL be the document title followed by ` (chunk <n>)`. Source URIs MUST NOT change.

#### Scenario: Front-matter title

- **WHEN** a Markdown file at `procedures/nsf.md` has front matter `title: "NSF Fee Procedure"`
- **THEN** its catalogue title is `NSF Fee Procedure`
- **AND** its source URI still ends with `procedures/nsf.md`

#### Scenario: No title anywhere

- **WHEN** a file has no front matter and no level-1 heading
- **THEN** its catalogue title is its relative path

#### Scenario: Impossible date in front matter

- **WHEN** a Markdown file's front matter has `updated: 2025-02-30` and a `title`
- **THEN** its catalogue title is that `title`
- **AND** the rest of the repository is ingested

#### Scenario: Switch off

- **WHEN** `retrieval.basics.document_profile` is off and a Markdown file has a front-matter `title`
- **THEN** its catalogue title is its relative path
