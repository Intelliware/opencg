Roadmap item: [`bind-audit-replay-provenance`](../../../ROADMAP.md#bind-audit-replay-provenance)

## Why

The `bind-audit-replay-provenance` roadmap item closes a disclosure risk in the pending audit replay feature. A text hash identifies content. Two documents with that content can have different titles, source URIs and access rules. The current design stores the first title and URI under the hash and can return them for a different document. A replaced or reclassified document can also have weaker access rules than the historical fragment.

## What changes

- Keep fragment text deduplicated per tenant and hash. Store the original title, source, URI and classification by entity ID on the retrieval record, in a column read only by replay.
- Require entitlement to both the recorded provenance and the live entity before returning historical content. Withhold historical text and metadata if the provenance is missing.
- Preserve the context hash, divergence calculation, replay API fields and replay-as checks.

## Capabilities

- `entitlement-audit` gains provenance-aware historical fragment disclosure.

## Impact

Apply this correction before merging or deploying audit replay. It extends the pending migration, retrieval writes, replay reads and entitlement checks. This Next-band item is a prerequisite for shipping audit replay safely, so it takes priority over subsequent replay work.
