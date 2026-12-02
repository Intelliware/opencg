## ADDED Requirements

### Requirement: Embedded document text

When `retrieval.basics.document_profile` is on, ingestion SHALL embed each text chunk as `embeddings.profile.document_prefix` followed by `embeddings.profile.document_template`, filled with the document title, the chunk's heading path and the chunk text, leaving out lines that would be empty. The catalogue `body` and the Qdrant payload `text` MUST remain the raw chunk text. Every point's payload MUST carry `embed_profile` set to `embeddings.profile.name`.

#### Scenario: Chunk with a title and headings

- **WHEN** a chunk of a document titled "Learning and Development: Unit Overview" starts under the headings `Learning and Development: Unit Overview > Services`, with profile `nomic-v1`
- **THEN** the embedded input begins with `search_document: Learning and Development: Unit Overview`, followed by the heading path line and the chunk text
- **AND** the stored body and payload text equal the chunk text alone
- **AND** the payload's `embed_profile` is `nomic-v1`

#### Scenario: Chunk with no headings

- **WHEN** a chunk has no heading path
- **THEN** the embedded input contains the prefix, the title and the chunk text, with no empty heading line

### Requirement: Markdown heading path on text chunks

The text chunker SHALL record, for each chunk, the path of Markdown ATX headings (levels 1 to 4) in force at the chunk's start, joined with ` > `, in the chunk's `heading_path` metadata. Headings inside fenced code blocks MUST be ignored. Code chunks MUST NOT get a heading path.

#### Scenario: Nested headings

- **WHEN** a chunk starts in a section under `# Policy`, `## Limits` and `### Wire transfers`
- **THEN** its `heading_path` is `Policy > Limits > Wire transfers`

#### Scenario: A heading resets its level

- **WHEN** a `## Exceptions` heading follows `### Wire transfers` under `## Limits`
- **THEN** a chunk starting after it has `heading_path` `Policy > Exceptions`

#### Scenario: Heading-like line in a code block

- **WHEN** a fenced code block contains a line starting with `# `
- **THEN** the heading path is unchanged by it

### Requirement: Document title from content

The git connector SHALL set a Markdown document's title to its YAML front-matter `title`, or else its first level-1 heading, or else its relative path. Chunk titles SHALL be the document title followed by ` (chunk <n>)`. Source URIs MUST NOT change.

#### Scenario: Front-matter title

- **WHEN** a Markdown file at `procedures/nsf.md` has front matter `title: "NSF Fee Procedure"`
- **THEN** its catalogue title is `NSF Fee Procedure`
- **AND** its source URI still ends with `procedures/nsf.md`

#### Scenario: No title anywhere

- **WHEN** a file has no front matter and no level-1 heading
- **THEN** its catalogue title is its relative path
