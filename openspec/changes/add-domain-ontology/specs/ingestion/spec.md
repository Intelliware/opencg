## ADDED Requirements

### Requirement: Kind induction after an ingestion run

When a run finishes with text extraction enabled and ontology induction enabled, the ingestion service SHALL run kind induction for the run's source once per chunk classification from which the run first created at least `min_new_concepts` concepts. Induction MUST NOT change the run's status, and the run summary MUST report the number of kinds created and reused, and the number of concepts kinded.

#### Scenario: A run with enough new concepts triggers induction

- **WHEN** a git run first creates 35 concepts, all from `public` chunks, and `min_new_concepts` is 20
- **THEN** induction runs once for that run's source
- **AND** the run summary reports kinds created, kinds reused and concepts kinded

#### Scenario: A small run skips induction

- **WHEN** a run first creates 5 concepts and `min_new_concepts` is 20
- **THEN** no induction call is made
- **AND** `opencg_kind_induction_total{outcome="skipped"}` increments

#### Scenario: Extraction off means no induction

- **WHEN** a run finishes with `providers.extraction.enabled = false`
- **THEN** no induction call is made

### Requirement: Ontology subcommands

The ingestion CLI SHALL provide `induce-kinds --source <uri-prefix>`, which runs kind induction over already-ingested content from that source, and `classify-concepts [--source <uri-prefix>] [--limit N]`, which assigns kinds to unkinded concepts in batches, obeying the grounding mode. Both MUST print a summary and record tokens under their own stages.

#### Scenario: Existing content gets kinds

- **WHEN** an operator runs `opencg-ingest induce-kinds --source git://opencg-corpus-retail-internal/` on a seeded stack
- **THEN** candidate kinds are created or reused from that source's concepts
- **AND** the command prints kinds created, kinds reused and concepts kinded

#### Scenario: Classification fills in unkinded concepts

- **WHEN** an operator runs `opencg-ingest classify-concepts --limit 100` and 100 unkinded concepts exist
- **THEN** each is assigned a kind or left unkinded according to the grounding mode
- **AND** each assignment has a lineage row with activity `classification`
- **AND** `opencg_tokens_total{stage="concept_classify"}` increases

#### Scenario: Strict classification leaves candidate kinds unassigned

- **WHEN** grounding is `strict` and the best kind for a concept is a candidate
- **THEN** the concept stays unkinded

### Requirement: Re-extraction with kinds and lineage

`re-extract` SHALL give the extractor each chunk's embedding for kind selection, read from the vector store by the chunk's point ID, or computed with the configured embedder and token-accounted when the point is missing. It MUST write the same lineage, kind assignment and link rows as the connector hook.

#### Scenario: A missing vector is recomputed

- **WHEN** `re-extract` reaches a chunk whose point is missing from the vector store
- **THEN** the chunk is embedded with the configured embedder and extracted with a kind subset
- **AND** the embedding's tokens are accounted

#### Scenario: Re-extraction records lineage

- **WHEN** `re-extract` extracts a concept from a chunk
- **THEN** an `extraction` lineage row cites the chunk with its current revision
