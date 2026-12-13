# demo-corpus Specification

## Purpose
Load a pinned, checksum-verified release of the synthetic Juniper Bay bank corpus alongside the showcase packs on the demo stack, with classification per folder, demo-only confidential domains and personas, and a check that nothing confidential reaches a reader, so retrieval and the benchmark can be exercised at bank scale.

## Requirements

### Requirement: Pinned corpus versions

The demo SHALL load a bulk corpus only from a version listed in the committed corpus manifest, which records each version's download URL, SHA-256 and divisions. Before ingesting anything, the seed MUST verify the downloaded archive against the manifest's checksum. On a mismatch, it MUST stop and delete the archive. Preparing a corpus MUST be safe while another seed or check prepares the same one: each run downloads and unpacks in its own folder, and a verified copy appears in one rename.

#### Scenario: Pinned version loads

- **WHEN** an operator runs `make demo-seed CORPUS=juniper-bay@<version>` for a version listed in the manifest
- **THEN** the archive is downloaded, its checksum matches, and the corpus is ingested after the showcase packs

#### Scenario: Checksum mismatch

- **WHEN** the downloaded archive's SHA-256 differs from the manifest
- **THEN** the seed exits non-zero before any corpus ingest, names the expected and actual checksums, and leaves no archive behind

#### Scenario: Unknown version

- **WHEN** `CORPUS` names a corpus or version not in the manifest
- **THEN** the seed exits non-zero and lists the versions it can load

#### Scenario: Concurrent preparation

- **WHEN** a seed and a corpus check prepare the same version at the same time, with no copy in the cache
- **THEN** neither overwrites the other's download, and both use the same complete, verified copy

#### Scenario: Local checkout for corpus development

- **WHEN** `CORPUS_DIR` points at a local corpus checkout
- **THEN** the seed copies it into a folder named by its content, loads it without a checksum check, and prints that the result is not from a pinned release

### Requirement: Classification per corpus folder

The seed SHALL ingest each `corpus/<division>/<class>/` folder as its own run, classified `public`, `internal` or `confidential:<division>` to match the folder. Corpus entities MUST have source URIs distinct from every showcase pack's, so a pack reset never selects a corpus entity. Before ingesting, the seed MUST fail if any corpus division is missing from the demo policy data's confidential domains or from the demo personas' domain roles.

#### Scenario: Confidential folder

- **WHEN** the corpus is seeded
- **THEN** every entity from `corpus/<division>/confidential/` is classified `confidential:<division>`, and every public and internal entity carries its folder's classification

#### Scenario: Counts match the catalogue

- **WHEN** the seed finishes
- **THEN** the live corpus entities by classification match the counts in the corpus's catalogue

#### Scenario: A catalogued document is missing

- **WHEN** the corpus catalogue lists a document whose file the corpus doesn't contain
- **THEN** the seed exits non-zero before ingesting and names the document, and the count check fails the same way

#### Scenario: Pack reset leaves the corpus alone

- **WHEN** an operator runs `make demo-reset PACK=retail` after seeding the corpus
- **THEN** no entity from the corpus's retail division is tombstoned

#### Scenario: Division without a policy domain

- **WHEN** a corpus version names a division that isn't a confidential domain in the demo policy data
- **THEN** the seed exits non-zero before ingesting and names the missing domain

#### Scenario: Re-seeding is safe

- **WHEN** the same corpus version is seeded twice
- **THEN** the second run creates no duplicate entities

### Requirement: Demo confidential domains only on the demo stack

The demo's confidential domains, for the packs and every corpus division, SHALL live in a demo-only policy data file that only the demo compose overlay loads into OPA. The base policy data, which every other stack loads, MUST NOT list any of them. With the overlay loaded, every decision MUST echo a revision that also covers the demo data. The seed MUST stop before changing any persona or document if OPA has not loaded the demo data.

#### Scenario: A plain group name opens nothing in a real deployment

- **WHEN** OPA runs with the base policy data only, and a principal holding `reader` and a role named after a demo division (such as `hr`) asks for a `confidential:<division>` candidate
- **THEN** the candidate is denied as `unknown_classification`

#### Scenario: The demo stack opens a division to its role

- **WHEN** OPA runs with the demo overlay, and a principal holding `reader` and a division's role asks for that division's `confidential:<division>` candidate
- **THEN** the candidate is allowed, and the decision's revision is the demo overlay's

#### Scenario: Seeding a stack started without the overlay

- **WHEN** `make demo-seed` runs and OPA, after being recreated, does not grant a demo domain to its role
- **THEN** the seed exits non-zero and says to start the stack with `make demo-up`

### Requirement: Corpus extraction is opt-in

Knowledge-graph text extraction SHALL be off for corpus ingest runs unless the operator opts in. When the operator opts in, the seed MUST print the chunk count, estimated cost and estimated time before extracting, for the chat provider and model the ingestion service is configured with. If the ingestion service's settings turn extraction off, the seed MUST stop before changing anything. The showcase packs' extraction behaviour is unchanged.

#### Scenario: Default seed makes no chat calls for the corpus

- **WHEN** the corpus is seeded without opting in to extraction
- **THEN** no chat-model tokens are recorded for corpus ingest runs

#### Scenario: Opt-in shows an estimate

- **WHEN** the corpus is seeded with extraction opted in
- **THEN** the seed prints the chunk count, estimated cost and estimated time before the first corpus extraction call

#### Scenario: Opt-in while extraction is turned off

- **WHEN** the corpus is seeded with extraction opted in, and `opencg.yaml` or the environment turns knowledge-graph extraction off
- **THEN** the seed exits non-zero before changing any persona or document, and says extraction is turned off

### Requirement: Personas for every corpus division

The demo personas SHALL include a domain role for every corpus division, and a dev service account that holds `reader` plus that division's role. `demo-compliance` MUST hold every domain role. `demo-reader` MUST hold no domain role.

#### Scenario: Division service account sees its division

- **WHEN** a division's service account retrieves for a question about that division's confidential document
- **THEN** fragments classified `confidential:<division>` may be returned, and no fragment from another division's confidential folder is

#### Scenario: Reader sees nothing confidential

- **WHEN** `demo-reader` retrieves for any corpus question
- **THEN** no fragment classified `confidential:*` is returned

### Requirement: Corpus leak and coverage check

`make demo-corpus-smoke` SHALL check a seeded corpus without calling a chat model. As `demo-reader` it retrieves every corpus question and fails on any confidential fragment, or on a leak term in a corpus fragment (source `git://opencg-corpus-…`); leak terms MUST NOT be matched outside the corpus. As each question's domain persona it reports the answering-document hit rate, overall and by division, without failing on it. CI MUST NOT require the corpus.

#### Scenario: A leak fails the check

- **WHEN** a corpus fragment returned to `demo-reader` contains a confidential fact's leak term
- **THEN** the check exits non-zero and reports the question, the term and the fragment's source

#### Scenario: A leak term in text from outside the corpus is not a leak

- **WHEN** a public demo-pack fragment returned to `demo-reader` contains a phrase that is also a confidential fact's leak term
- **THEN** the check does not report it as a leak

#### Scenario: A confidential fragment from outside the corpus still fails

- **WHEN** a fragment from outside the corpus classified `confidential:*` is returned to `demo-reader`
- **THEN** the check exits non-zero and reports the question and the fragment's source

#### Scenario: Embeddings but no chat calls

- **WHEN** the check runs
- **THEN** no chat-model tokens are recorded, and each question is still embedded by the stack's embedding model, so the check needs that model running

#### Scenario: Corpus not seeded

- **WHEN** the check runs and no corpus entities exist
- **THEN** it exits non-zero and says to run `make demo-seed CORPUS=…` first

#### Scenario: Coverage is reported

- **WHEN** the check finishes with no leaks
- **THEN** it prints the answering-document hit rate overall and per division, and exits zero

### Requirement: The corpus check fails closed

`make demo-corpus-smoke` MUST fail before retrieving when the corpus yields no confidential leak terms, and when the corpus asked for is not the one the last successful corpus seed loaded. With no record of a seed, it MAY assume a pinned version, whose content its checksum fixes, and MUST say so; it MUST NOT assume a `CORPUS_DIR` checkout.

#### Scenario: No leak terms to check

- **WHEN** the corpus's `facts/` folder is missing, empty, or has no confidential fact with a term
- **THEN** the check exits non-zero before retrieving, instead of passing with nothing checked

#### Scenario: Corpus changed since it was seeded

- **WHEN** the check runs with a `CORPUS_DIR` checkout edited since it was seeded, or a `CORPUS` other than the one seeded
- **THEN** it exits non-zero and says to seed that corpus first
