## 1. Persistence

- [x] 1.1 Extend the replay migration and shared schema readiness for the internal provenance column.
- [x] 1.2 Persist the included entities' provenance with the original audit row. Keep body deduplication by tenant and text hash.
- [x] 1.3 Read provenance through the replay-specific query and test that ordinary audit responses omit it.

## 2. Reconstruction and disclosure

- [x] 2.1 Reconstruct fragment metadata using its recorded entity provenance.
- [x] 2.2 Check historical and live entitlements before returning historical content and withhold older fragments that lack provenance.
- [x] 2.3 Add regressions for identical bodies, changed classification and missing provenance.

## 3. Verification

- [x] 3.1 Run offline checks and test fresh schema creation and reapplication.
- [x] 3.2 Run smoke and e2e. Update both OpenSpec changes and operator docs to match the combined implementation.
