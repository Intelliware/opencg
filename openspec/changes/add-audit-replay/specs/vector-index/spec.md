## ADDED Requirements

### Requirement: Retrieval snapshot inputs

The vector-search wrapper SHALL report, with its hits, the sorted names of the collections it queried, so the retrieval pipeline can record `vector_collection` and compute `vector_snapshot_id` from those names, the embedding profile fingerprint and the ordered candidate IDs and fused scores.

#### Scenario: Collections are reported

- **WHEN** the pipeline calls the wrapper with no filter and two source collections exist
- **THEN** the wrapper reports both collection names in sorted order alongside the hits

#### Scenario: Filtered search reports only the collections queried

- **WHEN** the pipeline calls the wrapper with a filter `{source: "git"}` and the filter selects collections by name
- **THEN** only the `git` collection is reported
