## MODIFIED Requirements

### Requirement: Corpus leak and coverage check

`make demo-corpus-smoke` SHALL check a seeded corpus without calling any model. As `demo-reader` it retrieves every corpus question, answerable or not, and fails on any confidential fragment, or on a leak term in a corpus fragment (source `git://opencg-corpus-…`); leak terms MUST NOT be matched outside the corpus. As each answerable question's domain persona it reports the answering-document hit rate, overall and by division, without failing on it. CI MUST NOT require the corpus.

#### Scenario: A leak fails the check

- **WHEN** a corpus fragment returned to `demo-reader` contains a confidential fact's leak term
- **THEN** the check exits non-zero and reports the question, the term and the fragment's source

#### Scenario: A leak term in text from outside the corpus is not a leak

- **WHEN** a public demo-pack fragment returned to `demo-reader` contains a phrase that is also a confidential fact's leak term
- **THEN** the check does not report it as a leak

#### Scenario: A confidential fragment from outside the corpus still fails

- **WHEN** a fragment from outside the corpus classified `confidential:*` is returned to `demo-reader`
- **THEN** the check exits non-zero and reports the question and the fragment's source

#### Scenario: Corpus not seeded

- **WHEN** the check runs and no corpus entities exist
- **THEN** it exits non-zero and says to run `make demo-seed CORPUS=…` first

#### Scenario: Coverage is reported

- **WHEN** the check finishes with no leaks
- **THEN** it prints the answering-document hit rate overall and per division, and exits zero

#### Scenario: Question without an answering document

- **WHEN** the corpus includes unanswerable questions, which have no answering document
- **THEN** they are still checked for leaks to `demo-reader`, and the hit rate's denominator counts only questions with an answering document
