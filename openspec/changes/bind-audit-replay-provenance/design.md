## Context

Audit replay reconstructs historic context using a tenant-scoped body store keyed by SHA-256 and a retrieval audit row with scores and returned entity IDs. Title, source URI and entitlement inputs describe the specific fragment occurrence. The catalogue overwrites those inputs on re-ingest.

## Decisions

1. Add a nullable internal JSONB column, `fragment_provenance`, to `opencg.audit_log` in the unshipped `118_audit_replay.sql`. The column maps each included entity ID to its original title, source, source URI and classification. Persist the map and insert any new deduplicated bodies in the same transaction. Read the column only via the tenant-scoped replay query. Exclude it from audit search, recent and detail responses. Keep `context_text` keyed by tenant and text hash for the body. A per-fragment table would require another join and index for metadata read with one audit row.
2. Reconstruct and verify the body and score from the stored hash and audit decision as before. Populate title and source URI from the recorded entity's provenance. Before returning historical text or display metadata, require current policy to allow the replayer for both the recorded provenance and the live entity. Batch each entitlement check and keep entity IDs intact for policy evaluation. For an absent or tombstoned live entity or missing recorded provenance, withhold the historical fragment. Compute hashes, outcomes and diffs before applying disclosure filtering. Reruns return current fragments and use the existing live disclosure check.
3. Ship this correction with audit replay and archive both deltas together after verification. An existing database can reapply the revised migration. If an interim body store has title and source URI columns, leave them in place and exclude them from all reads and writes. An interim replay row with no provenance keeps its integrity outcome and withholds historical fragment content. The recorded provenance follows the audit row's existing retention and legal-hold rules.

## Risks and open questions

The audit row will grow by the provenance map. Start with an internal JSONB column and measure its size alongside the body store. Historical replay may need a second OPA decision. A policy error must continue to fail closed. No product decision remains open for the proposed correction.
