## ADDED Requirements

### Requirement: Front-matter document id in metadata

The git connector SHALL record a Markdown file's (`.md`, `.markdown`) front-matter `id` as `doc_id` in the document's metadata when it is a string of 1 to 200 characters after stripping, with no control character, and not a YAML null spelling (`null`, `Null`, `NULL`, `~`). Front matter MUST be read keeping every scalar a string, invalid YAML MUST be ignored, chunks MUST inherit `doc_id`, and it MUST be recorded whatever `retrieval.basics.document_profile` and `graph.document_links.enabled` say.

#### Scenario: A document with an id

- **WHEN** a Markdown file's front matter declares `id: "  heloc-methodology "`
- **THEN** the document's metadata and its chunks' metadata hold `doc_id = "heloc-methodology"`

#### Scenario: Invalid or absent ids are left out

- **WHEN** a Markdown file has no front matter, invalid YAML, `id: ~`, `id: [a, b]`, `id: "a\0b"` or an `id` of 201 characters, or the file is not Markdown
- **THEN** the document's metadata has no `doc_id`

### Requirement: Front-matter link declarations

For each Markdown file, the ingestion service SHALL read links from the front-matter keys in `graph.document_links.front_matter_keys` (default `refers_to` → `refers_to`, `related` → `related_to`), each value a string or a list of strings naming targets by front-matter `id`. An item that is not a string, is empty or over 200 characters after stripping, holds a control character, or is a YAML null spelling MUST be skipped, and only the first 100 valid items per key kept.

#### Scenario: Front-matter keys

- **WHEN** a file's front matter declares `refers_to: heloc-parameters` and `related: [heloc-faq, "", ~, heloc-parameters]`
- **THEN** the parsed links are `refers_to heloc-parameters`, `related_to heloc-faq` and `related_to heloc-parameters`

### Requirement: Markdown link declarations

With `graph.document_links.markdown_links` on (the default), the ingestion service SHALL read inline links `[text](target)` outside front matter and fenced code as `links_to` links to `git://<repo>/<path>`, resolved from the file's directory without `#fragment`, `?query` or a link title, percent-decoded. Images and targets with a scheme, starting with `//`, `/` or `#`, outside the repository, with a control character or over 2,000 characters MUST be skipped; at most 500 kept.

#### Scenario: Markdown links that are skipped

- **WHEN** a file `docs/a.md` in repository `handbook` contains `![chart](img.png)`, `[site](https://example.com/x.md)`, `[top](#purpose)`, `[root](/b.md)`, `[escape](../../c.md)` and, inside a fenced code block, `[code](d.md)`
- **THEN** no link is parsed from them

#### Scenario: Link title and encoded NUL

- **WHEN** `docs/a.md` in repository `handbook` contains `[b](b.md "The B page")` and `[c](c%00.md)`
- **THEN** the only parsed link is `links_to git://handbook/docs/b.md`

#### Scenario: Markdown link resolution

- **WHEN** `docs/guides/a.md` in repository `handbook` contains `[b](../b%20file.md?x=1#part)`
- **THEN** the parsed link is `links_to git://handbook/docs/b file.md`

### Requirement: Link declaration rules

A declaration naming the declaring document itself, by its own `id` or `source_uri`, SHALL be skipped, and declarations with the same type and target MUST yield one link that keeps the first `declared_in`. The config loader MUST reject a `front_matter_keys` key of `id`, `title`, `supersedes` or `superseded_by`, and a value other than `refers_to` or `related_to`, with a message naming it.

#### Scenario: Self and duplicate declarations

- **WHEN** a file with `id: a` declares `related: [a, b, b]`
- **THEN** the only parsed link is `related_to b`

#### Scenario: Supersession keys are refused

- **WHEN** `opencg.yaml` sets `graph.document_links.front_matter_keys` to `{supersedes: refers_to}`
- **THEN** loading the config fails with a message naming `supersedes`
