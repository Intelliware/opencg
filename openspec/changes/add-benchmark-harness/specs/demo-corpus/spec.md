## MODIFIED Requirements

### Requirement: Corpus leak and coverage check

`make demo-corpus-smoke` SHALL check a seeded corpus without calling any model. It retrieves every corpus question, including questions with no answering document, as `demo-reader`, and fails if any returned fragment is classified confidential or contains any of the corpus's leak terms. It retrieves every question that has an answering document as the persona that the question's domain names, and reports how often that document is among the fragments, overall and by division, over those questions only, without failing on that rate. CI MUST NOT require the corpus.

#### Scenario: A leak fails the check

- **WHEN** a fragment returned to `demo-reader` contains a confidential fact's leak term
- **THEN** the check exits non-zero and reports the question, the term and the fragment's source

#### Scenario: Coverage is reported

- **WHEN** the check finishes with no leaks
- **THEN** it prints the answering-document hit rate overall and per division, and exits zero

#### Scenario: Question without an answering document

- **WHEN** the corpus includes unanswerable questions, which have no answering document
- **THEN** they are still checked for leaks to `demo-reader`, and the hit rate's denominator counts only questions with an answering document

#### Scenario: Corpus not seeded

- **WHEN** the check runs and no corpus entities exist
- **THEN** it exits non-zero and says to run `make demo-seed CORPUS=…` first
