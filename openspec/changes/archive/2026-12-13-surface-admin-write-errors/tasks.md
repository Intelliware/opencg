## 1. Roadmap and approval

- [x] 1.1 Set the `surface-admin-write-errors` item in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [x] 1.2 Owner approves the proposal and answers design.md's open questions; set the item to `in-progress` Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.
- [x] 1.3 Before starting, check whether PR #19 (`redesign-admin-ui`) has merged. If it has, rebase and apply design D7: keep its tokens and the `showTitle` prop in `EntityDetailView`, and put the docs sentence in `docs/ADMIN_UI.md` Checked 2026-12-11: PR #19 is still open, so no rebase; the docs sentence went in the README.

## 2. Shared write helper

- [x] 2.1 Add `services/admin-ui/src/lib/admin-write.ts` with `adminWrite(url, init, { action, success, toastErrors })` and its result type (design D1). It calls `checkProxyAuth` first and leaves that function unchanged
- [x] 2.2 Implement the message order from design D2 (policy outage, `detail.message`, string `detail`, validation `detail[].msg` with the field name, `message`, `error`, fallback), with the 300-character cap and the "didn't respond" message for a rejected `fetch`
- [x] 2.3 Implement the fixed 503 `policy_unavailable` message (design D3); never show its `detail.message`
- [x] 2.4 Add `src/lib/admin-write.test.ts` with `fetch` and `sonner` mocked. One case each for 200 with a body, 200 or 204 without one, 400, 401 (navigates to sign-in), 403 (permission-denied text), 404, 409, 422 `invalid_arguments`, 422 validation array, 500 JSON, 500 HTML, 503 `policy_unavailable` (raw message absent), another 503, and a rejected `fetch`. Assert the result, the toast and whether a success toast was shown

## 3. Entity tombstone proxy route

- [x] 3.1 Change `tombstoneEntity` in `src/lib/api.ts` and `src/app/api/proxy/entities/[id]/route.ts` to pass the pipeline's status and JSON body through, keep `authErrorResponse` for 401 and 403, and answer 502 `{ error: "Pipeline is unreachable." }` when the pipeline can't be reached (design D6)
- [x] 3.2 Extend `src/lib/api.test.ts`: a pipeline 503 `policy_unavailable` and a 404 reach the browser with the same status and body; the existing 403 case still passes

## 4. Confirmation dialog

- [x] 4.1 Add `src/components/ConfirmDialog.tsx` composed from `src/components/ui/dialog.tsx` (design D5): `role="alertdialog"`, title and description, focus on Cancel, destructive confirm button, optional labelled reason input whose empty value sends the caller's default, disabled confirm while busy. Don't edit `src/components/ui/`
- [x] 4.2 Add `src/components/ConfirmDialog.stories.tsx` with plain, with-reason and busy stories, rendered open, in both themes
- [x] 4.3 Add `src/components/ConfirmDialog.test.tsx`: Cancel and Esc call nothing, confirm passes the typed reason or the default, initial focus is on Cancel, confirm is disabled while busy

## 5. Move the call sites

- [x] 5.1 `CandidateEdgeRow`: promote, demote and edit type use `adminWrite` with their success toasts; Delete opens `ConfirmDialog` with a reason (default "admin review"). Busy clears on every outcome; refresh only on success. Update its tests (failure keeps the row and doesn't refresh; success toasts and refreshes) and add a story with the dialog open
- [x] 5.2 `ConceptActions` in `src/app/graph/GraphActions.tsx`: promote, demote and merge use `adminWrite` (merge keeps `window.prompt`); Tombstone opens `ConfirmDialog` with a reason and pushes to `/graph` only on success. `VocabCreateForm` uses `adminWrite` and keeps its inputs on failure. Add or extend tests for both
- [x] 5.3 `VocabRow`: Save uses `adminWrite` ("Description saved"); Deprecate opens `ConfirmDialog` with a reason (default "admin deprecation"). Update its tests and stories
- [x] 5.4 `EntityDetailView`: replace `confirm()` with `ConfirmDialog` (no reason field, as the API takes none); use `adminWrite` with `toastErrors` on and keep the inline `PermissionDenied` and error box, now showing the pipeline's message. Add a test for a 503 `policy_unavailable` tombstone
- [x] 5.5 Check: `rg -n "checkProxyAuth" services/admin-ui/src` lists only `proxy-client.ts`, `admin-write.ts`, the read paths and `RunNowPanel`; `rg -n "confirm\(" services/admin-ui/src --glob '!**/*.test.*'` finds no browser `confirm()`

## 6. End-to-end tests

- [x] 6.1 In `e2e/graph.spec.ts`, add "a failed promote shows the policy-outage message": `page.route("**/api/proxy/graph/edges/*/promote", …)` fulfils 503 `{ "detail": { "code": "policy_unavailable", "message": "ConnectError: opa:8181" } }`; click Promote on one of the current run's candidates; expect the toast, no "opa:8181" on the page, the row still listed, and `pipeline.edges("candidate")` still containing the edge. Unroute before the test ends
- [x] 6.2 Update the existing flows to confirm in the dialog instead of `page.once("dialog")`: relationship delete and vocabulary deprecate in `graph.spec.ts`, entity tombstone in `entities.spec.ts` (both tests), and the reader's denied tombstone and the deprecate clean-up in `auth.spec.ts`. The denied tombstone still expects the permission-denied alert
- [x] 6.3 Run `make e2e` against the live stack Run 2026-12-11 on a fresh-volume stack, oidc mode: 24 passed, 1 skipped (the none-mode banner test).

## 7. Documentation

- [x] 7.1 Add one sentence to the README's Admin UI section (or `docs/ADMIN_UI.md` if PR #19 has merged): a failed action shows the reason, and deleting, tombstoning and deprecating ask you to confirm first. Run `make check-docs`
- [x] 7.2 Add a CHANGELOG `[Unreleased]` entry under Fixed naming `surface-admin-write-errors`

## 8. Verification

- [x] 8.1 `pnpm --filter @opencg/admin-ui test`, `typecheck`, `lint` and `build-storybook` pass
- [x] 8.2 `make ci-static` passes (includes `check-roadmap`, `check-docs` and `check-agent-guides`)
- [x] 8.3 `make smoke` and `make e2e` pass against the live stack Run 2026-12-11 on a fresh-volume stack, oidc mode: smoke passed (34 checks), e2e 24 passed, 1 skipped. On a volume holding the Juniper Bay corpus, the smoke's candidate-queue check and the two candidate-review e2e tests can't find the run's candidates: 2,988 corpus candidates at confidence 1.0 fill the queue's first page. That is the same on `main` and not caused by this change.
- [x] 8.4 Manually, with OPA stopped on a local stack, promote a candidate and tombstone an entity; both show the policy-outage message and change nothing Checked 2026-12-11 with a throwaway Playwright script against the live stack (OPA stopped after the pages loaded): both showed the fixed message, no "opa:8181" on the page, the edge stayed a candidate and the entity stayed live.

## 9. Archive

- [x] 9.1 Run `openspec archive surface-admin-write-errors`, merging the spec delta into `openspec/specs/admin-ui/spec.md`, and delete the item from `ROADMAP.md` in the same pull request (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 9.1 Archive | Done |
