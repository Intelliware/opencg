## ADDED Requirements

### Requirement: Fragment provenance is specific to the retrieval

Successful retrievals SHALL store the original title, source, source URI and classification by included entity ID, atomically with the audit row and deduplicated bodies. Ordinary audit responses SHALL omit this provenance. Reconstruction MUST use the provenance recorded for that entity in that retrieval.

#### Scenario: Identical bodies have independent provenance

- **WHEN** two returned fragments in one tenant share a text hash and have distinct titles or source URIs
- **THEN** one body is stored for the tenant and hash
- **AND** replay of an entitled fragment returns the metadata recorded for its own entity and retrieval

#### Scenario: Provenance is absent from ordinary audit responses

- **WHEN** a caller reads an audit row through recent, search or detail
- **THEN** the response omits provenance for every fragment

### Requirement: Historical disclosure requires provenance entitlement

Reconstruction MUST require current policy approval of both the recorded provenance and the live entity before returning any historical fragment text or metadata. Missing provenance and missing or tombstoned entities MUST cause withholding. Withholding SHALL preserve the replay outcome.

#### Scenario: Current access cannot reveal a restricted historical version

- **WHEN** an entity's live classification allows the replayer but current policy evaluated on its recorded classification denies the replayer
- **THEN** reconstruction withholds its historical text, title and source URI
- **AND** an intact record can still return `verified`

#### Scenario: Interim record has no provenance

- **WHEN** an audit row contains replay hashes and scores but omits the fragment's recorded provenance
- **THEN** replay can verify the record's body and score
- **AND** the fragment's text, title and source URI are withheld
