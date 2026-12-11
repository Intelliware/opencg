## ADDED Requirements

### Requirement: Retrieval snapshot inputs

Both `VectorIndex.search` and `VectorIndex.search_all` SHALL report, with their hits, the sorted names of the collections they actually queried, so the pipeline can record `vector_collection` and compute `vector_snapshot_id` from those names, the embedding profile fingerprint and the ordered candidate IDs and fused scores. A payload filter such as `{source: "git"}` MUST NOT narrow that list, since it filters points, not collections.

#### Scenario: search reports every collection it queried

- **WHEN** the dense leg calls `search` with `sources=None` and the collections `opencg_git` and `opencg_web` exist
- **THEN** the wrapper reports `["opencg_git", "opencg_web"]` alongside the hits

#### Scenario: A payload filter does not narrow the reported collections

- **WHEN** the dense leg calls `search` with `sources=None` and the filter `{source: "git"}` while `opencg_git` and `opencg_web` exist
- **THEN** both collections are reported, because both were queried with the filter as a payload condition

#### Scenario: search_all reports the prefix-matched collections

- **WHEN** `search_all` runs with prefix `opencg_` while `opencg_git`, `opencg_web` and `other` exist
- **THEN** the wrapper reports `["opencg_git", "opencg_web"]`
