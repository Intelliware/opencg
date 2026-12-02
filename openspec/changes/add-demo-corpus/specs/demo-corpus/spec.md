## ADDED Requirements

### Requirement: Pinned corpus versions

The demo SHALL load a bulk corpus only from a version listed in the committed corpus manifest, which records each version's download URL, SHA-256 and divisions. Before ingesting anything, the seed MUST verify the downloaded archive against the manifest's checksum. On a mismatch, it MUST stop and delete the archive.

#### Scenario: Pinned version loads

- **WHEN** an operator runs `make demo-seed CORPUS=juniper-bay@<version>` for a version listed in the manifest
- **THEN** the archive is downloaded, its checksum matches, and the corpus is ingested after the showcase packs

#### Scenario: Checksum mismatch

- **WHEN** the downloaded archive's SHA-256 differs from the manifest
- **THEN** the seed exits non-zero before any corpus ingest, names the expected and actual checksums, and leaves no archive behind

#### Scenario: Unknown version

- **WHEN** `CORPUS` names a corpus or version not in the manifest
- **THEN** the seed exits non-zero and lists the versions it can load

#### Scenario: Local checkout for corpus development

- **WHEN** `CORPUS_DIR` points at a local corpus checkout
- **THEN** the seed loads it without a checksum check and prints that the result is not from a pinned release

### Requirement: Classification per corpus folder

The seed SHALL ingest each `corpus/<division>/<class>/` folder as its own run, classified `public`, `internal` or `confidential:<division>` to match the folder. Corpus entities MUST have source URIs distinct from every showcase pack's, so a pack reset never selects a corpus entity. Before ingesting, the seed MUST fail if any corpus division is missing from the policy's confidential domains or from the demo personas' domain roles.

#### Scenario: Confidential folder

- **WHEN** the corpus is seeded
- **THEN** every entity from `corpus/<division>/confidential/` is classified `confidential:<division>`, and every public and internal entity carries its folder's classification

#### Scenario: Counts match the catalogue

- **WHEN** the seed finishes
- **THEN** the live corpus entities by classification match the counts in the corpus's catalogue

#### Scenario: Pack reset leaves the corpus alone

- **WHEN** an operator runs `make demo-reset PACK=retail` after seeding the corpus
- **THEN** no entity from the corpus's retail division is tombstoned

#### Scenario: Division without a policy domain

- **WHEN** a corpus version names a division that isn't a confidential domain in the policy data
- **THEN** the seed exits non-zero before ingesting and names the missing domain

#### Scenario: Re-seeding is safe

- **WHEN** the same corpus version is seeded twice
- **THEN** the second run creates no duplicate entities

### Requirement: Corpus extraction is opt-in

Knowledge-graph text extraction SHALL be off for corpus ingest runs unless the operator opts in. When the operator opts in, the seed MUST print the chunk count, estimated cost and estimated time before extracting. The showcase packs' extraction behaviour is unchanged.

#### Scenario: Default seed makes no chat calls for the corpus

- **WHEN** the corpus is seeded without opting in to extraction
- **THEN** no chat-model tokens are recorded for corpus ingest runs

#### Scenario: Opt-in shows an estimate

- **WHEN** the corpus is seeded with extraction opted in
- **THEN** the seed prints the chunk count, estimated cost and estimated time before the first corpus extraction call

### Requirement: Personas for every corpus division

The demo personas SHALL include a domain role for every corpus division, and a dev service account that holds `reader` plus that division's role. `demo-compliance` MUST hold every domain role. `demo-reader` MUST hold no domain role.

#### Scenario: Division service account sees its division

- **WHEN** a division's service account retrieves for a question about that division's confidential document
- **THEN** fragments classified `confidential:<division>` may be returned, and no fragment from another division's confidential folder is

#### Scenario: Reader sees nothing confidential

- **WHEN** `demo-reader` retrieves for any corpus question
- **THEN** no fragment classified `confidential:*` is returned

### Requirement: Corpus leak and coverage check

`make demo-corpus-smoke` SHALL check a seeded corpus without calling any model. It retrieves every corpus question as `demo-reader`, and fails if any returned fragment is classified confidential or contains any of the corpus's leak terms. It retrieves every question as the persona that the question's domain names, and reports how often the answering document is among the fragments, overall and by division, without failing on that rate. CI MUST NOT require the corpus.

#### Scenario: A leak fails the check

- **WHEN** a fragment returned to `demo-reader` contains a confidential fact's leak term
- **THEN** the check exits non-zero and reports the question, the term and the fragment's source

#### Scenario: Coverage is reported

- **WHEN** the check finishes with no leaks
- **THEN** it prints the answering-document hit rate overall and per division, and exits zero

#### Scenario: Corpus not seeded

- **WHEN** the check runs and no corpus entities exist
- **THEN** it exits non-zero and says to run `make demo-seed CORPUS=…` first
