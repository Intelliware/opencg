## ADDED Requirements

### Requirement: Declared document versions in metadata

The git connector SHALL read the YAML front matter of every Markdown file (`.md`, `.markdown`) with a loader that keeps every scalar a string, and MUST add these keys to the document's metadata when declared validly: `doc_id` (from `id`), `supersedes`, `superseded_by`, `version` and `effective`. Chunks MUST inherit them with the rest of the document's metadata. The keys MUST be recorded whatever `retrieval.supersession.enabled` and `retrieval.basics.document_profile` say.

#### Scenario: A superseded version's front matter

- **WHEN** a Markdown file's front matter declares `id: fee-schedule-v1`, `version: "1.3"`, `effective: 2025-11-03` and `superseded_by: fee-schedule`
- **THEN** the document's metadata holds `doc_id = "fee-schedule-v1"`, `version = "1.3"`, `effective = "2025-11-03"` and `superseded_by = ["fee-schedule"]`

#### Scenario: A current version's front matter

- **WHEN** a Markdown file's front matter declares `id: fee-schedule` and `supersedes: [fee-schedule-v1, fee-schedule-v0]`
- **THEN** the document's metadata holds `supersedes = ["fee-schedule-v1", "fee-schedule-v0"]`

#### Scenario: Files without front matter are unchanged

- **WHEN** a Markdown file has no front matter, or a file is not Markdown
- **THEN** its metadata holds only `path`, `ext` and `size`, as before

#### Scenario: Re-ingest fills in the keys

- **WHEN** a repository ingested before this change is ingested again
- **THEN** its Markdown documents' metadata gains the declared keys

### Requirement: Limits on declared versions

`doc_id`, `version` and `effective` SHALL be non-empty strings of at most 200 characters. `supersedes` and `superseded_by` MUST be stored as lists of such strings, at most 50 each, with a single string stored as a one-item list. Invalid values MUST be left out, and invalid YAML MUST NOT fail the file or the run.

#### Scenario: Invalid declarations are ignored

- **WHEN** a Markdown file's front matter declares `supersedes: {a: b}` and an `id` of 300 characters
- **THEN** the document's metadata has neither `supersedes` nor `doc_id`
- **AND** the file is still ingested

#### Scenario: Invalid YAML

- **WHEN** a Markdown file's front matter is not valid YAML
- **THEN** the file is ingested with only `path`, `ext` and `size` in its metadata
