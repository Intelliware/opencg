## Why

The admin UI's graph and vocabulary controls report most failures as success. `checkProxyAuth` in `services/admin-ui/src/lib/proxy-client.ts` returns `{ kind: "ok" }` for every status except 401 and 403, and the write call sites treat "ok" as "it worked": they clear the busy state and call `router.refresh()`. A 404, 409, 422, 500 or 503 on promote, demote, edit, delete, tombstone, merge, create or deprecate looks the same as success, with no message. That includes the pipeline's 503 `policy_unavailable`, which the graph entitlement checks return whenever OPA can't be reached. The operator only notices when the row is still there after the refresh, and never learns why.

Three destructive actions also run on a single click: deleting a candidate relationship, tombstoning a concept and deprecating a relationship type. Entity tombstone asks through the browser's `confirm()`, which can't be styled, tested without a special handler, or reached by the suite's accessibility checks. The entity tombstone proxy route also throws away the pipeline's status and reason, replacing every failure with a 502 "tombstone failed".

This is the `surface-admin-write-errors` item in `ROADMAP.md`'s **Now** band (status `ready`, size S, from the admin UI usability audit of 2026-12-10). The Now band's programme is the gemma4:31b benchmark; this item sits outside that programme but was added to Now because it makes the admin UI lie to operators about writes to the catalogue and graph, which the benchmark's reviewers and demo audiences use. It stays within the item's Scope.

## What Changes

- **A shared client write helper**, `adminWrite` in `src/lib/admin-write.ts`. Every admin UI write to `/api/proxy/**` goes through it. It:
  - keeps today's 401 behaviour (redirect to sign-in) and 403 behaviour (the permission-denied message);
  - treats any other non-2xx response, or a request that never gets a response, as a failure: it shows the pipeline's own message in an error toast and returns a failure, so the caller doesn't refresh;
  - shows a fixed, plain message for a 503 `policy_unavailable`, saying nothing was changed and to try again, instead of the raw OPA error text;
  - shows a success toast named for the action (for example "Relationship promoted") and returns the parsed body.
- **Call sites moved onto the helper:** promote, demote, edit type and delete on candidate relationships (`CandidateEdgeRow`); promote, demote, merge and tombstone on concepts, and creating a relationship type (`GraphActions.tsx`); saving and deprecating a relationship type (`VocabRow`); and tombstoning an entity (`EntityDetailView`). Each clears its busy state on every outcome. The ingestion "Run now" panel already reports errors and toasts success, so it is unchanged.
- **A shared `ConfirmDialog` component** in `src/components/`, built on the vendored Radix dialog already in `src/components/ui/dialog.tsx`. Deleting a relationship, tombstoning a concept or an entity, and deprecating a relationship type each open it first. It names what will change, starts with focus on Cancel, and for actions whose API takes a reason it offers an optional reason field instead of today's fixed strings. Entity tombstone's browser `confirm()` goes away.
- **Merge and edit type keep their browser prompts** for now, but their requests go through the helper. The merge concept picker belongs to `redesign-admin-graph-and-vectors`.
- **The entity tombstone proxy route passes the pipeline's status and body through** instead of collapsing every failure into a 502.
- **Tests:** vitest for the helper at each status (200, 401, 403, 404, 409, 422, 500, 503 `policy_unavailable`, another 503, and a network failure); vitest and stories for `ConfirmDialog`; updated component tests; and a Playwright test that stubs a failed promote and checks that the error is shown and the row stays. Existing e2e flows that delete, deprecate or tombstone click the dialog's confirm button instead of accepting a browser dialog.
- **Docs:** one sentence in the README's Admin UI section (or `docs/ADMIN_UI.md`, if PR #19 has landed first), and a CHANGELOG entry.

No pipeline, API, policy or database change. No new dependency: `sonner` and `@radix-ui/react-dialog` are already installed.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `admin-ui`: adds requirements that admin writes report their outcome (success toast, the pipeline's error message, a policy-outage message for 503 `policy_unavailable`), that proxy routes keep the pipeline's write errors, that destructive actions are confirmed in an accessible dialog, and that unit and e2e tests cover write failures.

## Impact

- **Code:** `services/admin-ui/src/lib/admin-write.ts` (new) and its tests; `src/components/ConfirmDialog.tsx` (new) with stories and tests; `CandidateEdgeRow.tsx`, `VocabRow.tsx`, `src/app/graph/GraphActions.tsx`, `src/app/entities/[id]/EntityDetailView.tsx` and their tests and stories; `src/app/api/proxy/entities/[id]/route.ts` and `src/lib/api.ts` (`tombstoneEntity`); e2e specs `graph.spec.ts`, `entities.spec.ts` and `auth.spec.ts`. `checkProxyAuth` stays as it is for read paths, and the helper builds on it.
- **Users:** operators see why a write failed, and confirm before anything is deleted, tombstoned or deprecated. Successful writes now show a toast, which the baseline spec already requires for promote.
- **Neighbours:**
  - PR #19 (`redesign-admin-ui`) restyles `src/components/ui/dialog.tsx` and touches a few lines of `GraphActions.tsx` and `EntityDetailView.tsx`. This change doesn't edit `src/components/ui/` and uses only tokens that exist on `main`, so whichever lands second resolves small textual conflicts. Design decision 7 covers the sequencing.
  - `redesign-admin-graph-and-vectors` (a #19 follow-up) replaces the merge prompt with a concept picker. It calls the same helper.
  - `add-permission-aware-admin-actions` (a #19 follow-up) disables actions the user's role can't take. Until then, and for any 403 it misses, this change still shows the permission-denied message.
- **Roadmap:** the item is set to `proposed` with Owner `emphilip`; the archive pull request deletes it.
