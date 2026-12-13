## Context

The admin UI writes to the pipeline through Next route handlers under `src/app/api/proxy/**`. The graph handler (`api/proxy/graph/[...path]/route.ts`) forwards the pipeline's status and body unchanged, except that a pipeline 401 or 403 becomes the admin UI's own auth body (`authErrorBody` in `src/lib/auth/errors.ts`). The entity tombstone handler (`api/proxy/entities/[id]/route.ts`) does not: `tombstoneEntity` returns `null` on any non-2xx, and the route answers 502 `{ error: "tombstone failed" }`.

In the browser, every write calls `checkProxyAuth(res, action)`, which handles 401 and 403 and returns `{ kind: "ok" }` for everything else. The audit of 2026-12-10 found these write call sites:

| File | Writes | Confirmation today | Reports failure today |
|---|---|---|---|
| `src/components/CandidateEdgeRow.tsx` | promote, demote, edit type (`window.prompt`), delete | none | 401/403 only |
| `src/app/graph/GraphActions.tsx` `ConceptActions` | promote, demote, merge (`window.prompt` for IDs), tombstone | none | 401/403 only |
| `src/app/graph/GraphActions.tsx` `VocabCreateForm` | create relationship type | n/a | 401/403 only |
| `src/components/VocabRow.tsx` | save description, deprecate (fixed reason "admin deprecation") | none | 401/403 only |
| `src/app/entities/[id]/EntityDetailView.tsx` | tombstone | browser `confirm()` | inline, status code only ("Tombstone failed (502)") |
| `src/app/ingestion/RunNowPanel.tsx` | start a git run | n/a | yes: inline and toast, success toast |

The other proxy callers (`GraphExplorer`, `VectorExplorer`, `ConceptSearch`) are reads and are out of scope.

The pipeline's error bodies come in four shapes:

- `{ "detail": "concept not found" }`: a plain `HTTPException`, used for 400 (invalid state, `ValueError`) and 404;
- `{ "detail": { "code": "...", "message": "..." } }`: `invalid_arguments` (422) and `policy_unavailable` (503, from `security.py` and `admin_routes.py`, whose `message` is the raw OPA exception text);
- `{ "detail": [ { "loc": [...], "msg": "...", "type": "..." } ] }`: FastAPI request validation (422);
- the admin UI's own `{ "error": "...", "message"?: "..." }` from route handlers, and a Next HTML error page when a route handler throws.

`sonner` is installed and mounted (`src/components/ui/sonner.tsx`), and `@radix-ui/react-dialog` is installed and vendored as shadcn's `src/components/ui/dialog.tsx`. PR #19 (`redesign-admin-ui`) keeps both and changes `dialog.tsx` only in its motion duration and close-button size.

## Goals / Non-Goals

**Goals:**

- No admin write reports success unless the response was 2xx.
- A failed write tells the operator why, in the pipeline's words, and a policy outage says so plainly.
- A successful write confirms itself with a toast.
- Deleting, tombstoning and deprecating need a deliberate second step that keyboard and screen-reader users can complete.
- Each status the helper handles has a unit test, and one e2e test proves a failed promote is visible.

**Non-Goals:**

- The merge concept picker (`redesign-admin-graph-and-vectors`). Merge and edit type keep `window.prompt`.
- Disabling actions the user may not take (`add-permission-aware-admin-actions`).
- Read paths and their empty or error states, which PR #19 and its follow-ups own.
- Retrying failed writes, optimistic updates, or undo.
- Pipeline changes, such as new error codes or a 409 for conflicting transitions.
- Restyling the vendored dialog or adding design tokens (PR #19).

## Decisions

### D1. One write helper on top of `checkProxyAuth`

`src/lib/admin-write.ts` exports:

```ts
type AdminWriteResult<T> =
  | { ok: true; body: T | null }
  | { ok: false; kind: "signin" | "denied" | "error"; status: number | null; message: string; action?: string };

async function adminWrite<T = unknown>(
  url: string,
  init: RequestInit,
  opts: { action: string; success?: string; toastErrors?: boolean },
): Promise<AdminWriteResult<T>>;
```

`action` is the existing phrase ("promote this relationship"), used for the permission-denied text and the fallback error. `success` is the toast text; omit it to show none. `toastErrors` defaults to `true`; `EntityDetailView` keeps its inline `PermissionDenied` and error box as well as the toast.

The helper calls `fetch`, passes the response to `checkProxyAuth` unchanged, and then checks `res.ok`. `checkProxyAuth` stays as it is, because read paths rely on it and changing its meaning of "ok" would touch them too.

*Alternatives:* make `checkProxyAuth` return an error kind for other statuses. That changes every read caller at once, which is PR #19's territory. A React hook (`useAdminWrite`) owning the busy state: tidier for some callers, but `ConceptActions` and `CandidateEdgeRow` share one busy flag across several actions, and a plain function is easier to test per status.

### D2. Message extraction, in a fixed order

For a non-2xx response the helper reads the body once as text, tries to parse it as JSON, and takes the first of:

1. `detail.code === "policy_unavailable"` → the policy-outage message (D3);
2. `detail.message` when `detail` is an object;
3. `detail` when it is a string;
4. the first `detail[].msg` when `detail` is an array, prefixed with the last `loc` element when there is one;
5. `message`, then `error`, from an admin UI route handler's body;
6. otherwise `Couldn't <action> (HTTP <status>).`

The text is trimmed and capped at 300 characters. A non-JSON body, such as Next's HTML error page, falls through to 6. If `fetch` rejects, the result is `status: null` with `Couldn't <action>: the admin UI server didn't respond.`

*Why this order:* it covers every shape the pipeline and the route handlers produce today without the helper knowing which route it called. *Alternative:* per-call error maps. They would drift from the pipeline, and the pipeline's messages ("edge not found", "invalid concept state") are already readable.

### D3. A fixed message for 503 `policy_unavailable`

The toast reads: "Couldn't check your permissions because the policy service is unavailable. Nothing was changed; try again in a moment." The pipeline's `detail.message` is not shown, because it is the raw exception from the OPA client and can name internal hosts and ports. Other 503s use D2's normal order.

*Alternative:* show the pipeline's message. It is unhelpful to an operator and leaks deployment details into the browser.

### D4. Success toasts and refresh stay with the caller

Each call site passes a success message ("Relationship promoted", "Relationship demoted", "Relationship type changed", "Relationship deleted", "Concept promoted", "Concept demoted", "Concepts merged", "Concept tombstoned", "Relationship type added", "Description saved", "Relationship type deprecated", "Entity tombstoned"). On `ok: true` the caller does what it does today: `router.refresh()`, or `router.push("/graph")` after a concept tombstone. On `ok: false` it does nothing except clear its busy state, so the row and the form input stay as they were. The baseline "Graph relationship management" requirement already expects a "promoted" toast, which the code doesn't show today.

### D5. `ConfirmDialog` composed from the vendored Radix dialog

`src/components/ConfirmDialog.tsx` is a controlled component:

```ts
<ConfirmDialog
  open={open}
  onOpenChange={setOpen}
  title="Delete this relationship?"
  description="It is tombstoned and leaves the candidate queue. You can't undo this from the admin UI."
  confirmLabel="Delete"
  reason={{ defaultValue: "admin review" }}   // optional; omitted for entity tombstone
  busy={busy}
  onConfirm={(reason) => remove(reason)}
/>
```

It renders `Dialog`, `DialogContent`, `DialogHeader`, `DialogTitle`, `DialogDescription` and `DialogFooter` from `src/components/ui/dialog.tsx`, with `role="alertdialog"` on the content, focus starting on Cancel, a `destructive` confirm button, and an optional single-line reason input labelled "Reason (recorded in the audit log)". An empty reason sends the caller's existing default, so audit rows never get an empty reason. Esc, the close button and Cancel all close without sending anything. While `busy`, the confirm button is disabled; the dialog closes when the write finishes, whether it succeeded or not, and the toast reports the outcome.

It is used for: deleting a relationship (`CandidateEdgeRow`), tombstoning a concept (`ConceptActions`), deprecating a relationship type (`VocabRow`), and tombstoning an entity (`EntityDetailView`, replacing `confirm()`).

*Alternatives:* `@radix-ui/react-alert-dialog`, which is the semantically exact primitive but a new dependency, and PR #19 standardises on `Dialog`; `role="alertdialog"` with focus on Cancel gives the same behaviour. Keep `window.confirm`: it can't carry a reason, can't be styled or themed, and needs Playwright's `page.once("dialog")` workaround. Wait for PR #19: it would leave single-click deletes in place for longer, and #19 adds no confirmation component.

### D6. The entity tombstone route passes the pipeline's response through

`tombstoneEntity` in `src/lib/api.ts` returns the pipeline `Response` (or a result type carrying status and body) instead of `null` on failure, and the route answers with the pipeline's status and JSON body, as the graph route does. A thrown `PipelineAuthError` still becomes `authErrorResponse`. A network failure to the pipeline answers 502 with `{ error: "Pipeline is unreachable." }`, matching `runGit`.

*Why:* without this, the helper can only ever show "tombstone failed" for entities, and a policy outage looks like a gateway error.

### D7. Sequencing with PR #19

This change can land on `main` before or after PR #19:

- It does not edit `src/components/ui/`, and uses only tokens that exist on `main` (`destructive`, `muted-foreground`). If #19 lands first, `ConfirmDialog` picks up #19's dialog motion and close-button fixes for free, and the rebase maps any `text-red-600`-style class to #19's tokens.
- The overlapping files are `GraphActions.tsx` (#19 changes the `VocabCreateForm` layout classes) and `EntityDetailView.tsx` (#19 adds a `showTitle` prop and changes the error box's classes). The conflicts are a few lines each; the second to land keeps both changes.
- #19's Storybook accessibility check covers every story. `ConfirmDialog`'s stories render it open with a title and description so they pass axe; if this lands first, #19's rebase picks the stories up with no exception entry.
- Docs: if `docs/ADMIN_UI.md` exists on `main` when this is implemented (it arrives with #19), the sentence goes there; otherwise it goes in the README's Admin UI section and #19's rebase moves it.

*Alternative:* block on #19. That ties a small correctness fix to a large redesign with its own review queue.

### D8. Tests

- `src/lib/admin-write.test.ts` mocks `fetch` and asserts, for each of 200 (with and without a body), 400, 401, 403, 404, 409, 422 (both the `invalid_arguments` and the validation-array shapes), 500 (JSON and HTML bodies), 503 `policy_unavailable`, another 503, and a rejected `fetch`: the result, the toast call (`sonner` mocked), and that the 401 navigates to sign-in.
- Component tests for each migrated call site assert that a failed write leaves the row and does not call `router.refresh()`, and that a success toasts and refreshes. `ConfirmDialog.test.tsx` covers cancel, Esc, confirm with and without a reason, and initial focus.
- `ConfirmDialog.stories.tsx` shows the plain, with-reason and busy states.
- E2E (`graph.spec.ts`): a new test uses `page.route` on `**/api/proxy/graph/edges/*/promote` to answer 503 `{ "detail": { "code": "policy_unavailable", "message": "..." } }`, clicks Promote on one of this run's candidates, and expects the policy-outage toast, the row still listed, and the edge still a candidate through the pipeline API. It is the suite's first `page.route` stub; `watchPage`'s failed-request check runs only in the navigation spec, so the stubbed 503 doesn't trip it. The existing delete, deprecate and tombstone flows in `graph.spec.ts`, `entities.spec.ts` and `auth.spec.ts` click the dialog's confirm button instead of using `page.once("dialog")`.

## Risks / Trade-offs

- **Toasts can be missed** → errors also leave the row and inputs unchanged, `EntityDetailView` keeps its inline error, and sonner's error toasts are announced through its live region.
- **A new confirmation step slows bulk candidate review** → only delete needs it; promote and demote stay one click. Bulk actions are not in scope.
- **Pipeline messages are written for developers** ("invalid edge state") → acceptable for an admin audience; better wording belongs in the pipeline, as a separate change.
- **Conflicts with PR #19** → limited to a few lines in two files (D7).
- **Hydration** → the dialog's content is mounted only while open, as Radix does by default, so server and client render the same markup.

## Migration Plan

No data or configuration migration. The change ships as one pull request; rolling back is a revert. Operators see the new toasts and dialogs after the admin UI image is rebuilt.

## Open Questions

- Should merge also go through `ConfirmDialog`, since it folds concepts together? This proposal says no: the prompt is already a deliberate step and `redesign-admin-graph-and-vectors` replaces it with a picker that can include its own confirmation. The owner may decide otherwise at approval.
- Should a successful demote or delete offer "Undo"? Out of scope here; it needs pipeline support for reversing a tombstone.

## How this is judged

- The audit's reproduction passes: with a stubbed 4xx, 5xx or 503 `policy_unavailable`, every write in the table above shows an error toast and leaves the page unchanged.
- `rg -n "checkProxyAuth" services/admin-ui/src` finds it only in `proxy-client.ts`, `admin-write.ts`, the read paths and `RunNowPanel` (which already checks `res.ok`), and `rg -n "confirm\(" services/admin-ui/src --glob '!**/*.test.*'` finds no browser `confirm()`.
- The helper's vitest covers every status in D8, and `make e2e` passes with the new failed-promote test.
