## Context

The README's `## Admin UI` section is a route table (`/`, `/queries`, `/vectors`, `/entities`, `/ingestion`, `/graph`, plus the Test pages `/chat` and `/agent`, and `/help`, which covers connecting an AI tool). `docs/STYLE.md` fixes the README's H2 outline, and `scripts/check-docs.py` enforces it (`README_SECTIONS`), with a 2,500-word cap on prose. The Playwright e2e suite already signs in as `alice` (admin) and `bob` (reader) against the bundled Keycloak, and the demo overlay seeds personas and the pinned Juniper Bay corpus.

A preview from `main` on 2026-12-11, against a dev stack in `none` mode, showed the unauthenticated banner on every page, the graph map drawing one node at full canvas size, and a 404 on a query page picked by its audit ID. The script must control all three.

## Goals / Non-Goals

**Goals:**

- A newcomer sees what the admin UI does from the README, without running anything.
- Anyone can regenerate every screenshot with one command on a fresh demo stack.
- A pull request can't change the admin UI without updating its guide, unless it says why.

**Non-Goals:**

- Visual regression testing. Screenshots are documentation, not test oracles; the e2e suite asserts on the DOM.
- Dark-theme or phone screenshots (open question 2).
- Screenshots in CI.

## Decisions

### D1. A README section plus the existing guide, extended

The README gets `## See it in action` with four to six screenshots, and the page-by-page guide is the existing `docs/ADMIN_UI.md`, extended with a screenshot, purpose, actions and role differences per page. Its "The pages" table stays; the README's duplicate route table becomes a summary that links to it. No new docs file and no new README Documentation row.

**Decision (owner, 2026-12-15):** extend `docs/ADMIN_UI.md` instead of creating `docs/ADMIN-UI.md`. **Rationale:** the file already exists on `development` with the layout, pages, chat, agent, palette, shortcuts, themes and sign-in modes, and the README already links it. A second guide would split the facts; one home per fact. The README is for deciding and first use (`docs/STYLE.md`), so it shows the highlights; the guide is reference. "Link, don't duplicate" puts the route table in one place.

**Placement:** after `## Try the demo`, because the screenshots show the demo's data and the reader has just seen how to load it. `README_SECTIONS` and the outline in `docs/STYLE.md` gain it in that position.

### D2. Screenshots come from a script, signed in, on the demo stack

`make screenshots` runs `pnpm --filter @opencg/admin-ui exec playwright test -c playwright.screenshots.config.ts` against a running demo stack (`make demo-up && make demo-seed`, with the corpus loaded).

- **Sign-in:** the e2e suite's existing sign-in helper as `alice` (admin), so admin actions are visible and the unauthenticated banner never appears. Pages whose reader view differs (a denied action) also get a reader shot as `bob`, used only in the guide.
- **Conditions:** viewport 1440 × 900, `deviceScaleFactor` 2, `colorScheme: "light"`, `reducedMotion: "reduce"`, a fixed `timezoneId` and `locale`, and network idle plus each page's ready marker before capture. The graph map waits for its layout to settle and frames a chosen concept at depth 2.
- **Choosing records:** by stable content, never by ID: a query is created by the script itself through the pipeline (a fixed question as a fixed persona) and found by its query text; an entity is found by title ("Personal Banking Fee Guide"); a concept by name. So the script runs on any fresh demo stack.
- **Output:** `docs/images/admin-ui/<page>.png`, overwritten. The script fails if any page shows an error state, a 404, or the unauthenticated banner.
- **Size:** PNGs above 600 KB fail `make check-docs`. The scale is fixed at 2×; the script never falls back to a lower one. If a PNG is too large, crop or reframe that page's shot.

**Alternatives:** hand-taken screenshots (stale and inconsistent); screenshots in CI (the CI stack has no corpus and no chat key, so pages would be nearly empty).

### D3. The rule, and how it is checked

- **Written rule:** the agent guides, `CONTRIBUTING.md` ("Changing the admin UI") and the pull request template get one line: a pull request that changes what an admin UI page shows or does updates `docs/ADMIN_UI.md` and reruns `make screenshots`.
- **Check:** `scripts/check-ui-guide.py --base <ref>` lists files changed since the merge base. If any match `services/admin-ui/src/app/**` or `services/admin-ui/src/components/**` (`globals.css` lives in `src/app/`, so styles are covered), other than `services/admin-ui/src/app/api/**` (server route handlers that proxy to the pipeline; nothing visible), `*.test.*`, `*.stories.*` and `__tests__/`, then `docs/ADMIN_UI.md` or a file under `docs/images/admin-ui/` must also change. Otherwise it fails with the list of UI files and the fix.
- **Waiver:** a commit whose message has the trailer `UI-guide: unchanged (<reason>)` waives the UI files changed by the branch's own non-merge commits up to and including the most recent such commit. UI files changed by later commits need a guide update or a new waiver. "Branch's own commits" means `git log --no-merges --not <base>`, so commits brought in by merging the base branch never count. The reason is required and printed in the job log.
- **CI:** a step in the `static` job on `pull_request` events, after `actions/checkout` with `fetch-depth: 0`, comparing with `origin/${{ github.base_ref }}`. On `push` and `schedule` it doesn't run. `make check-ui-guide` runs it locally with `BASE=origin/development` by default (pull requests target `development`; CI uses the pull request's real base ref).

**Rationale:** the owner asked for a rule; a rule nobody checks decays. A path-based check is cheap and predictable, and the waiver keeps refactors from being blocked.

**Alternatives:** visual diffs of screenshots in CI (needs a seeded stack per pull request); a PR-template checkbox alone (not enforced).

## Risks / Trade-offs

- **[Screenshots drift between pull requests that waive the check]** → the waiver needs a reason in the log; the release checklist reruns `make screenshots` before each release.
- **[Large binary churn]** → about ten files, at most 600 KB each, replaced rather than added; old versions stay only in git history.
- **[Open admin UI pull requests must add guide updates]** → expected; their authors rerun the script after rebasing. The first one to land after this change sets the guide's content for its pages.
- **[Screenshots show demo data that looks like a real bank]** → the corpus is synthetic (the fictional Juniper Bay Financial Group); the README says so beside the screenshots.

## Migration Plan

Docs and tooling only. Land the check after the guide and the first screenshots exist, in the same pull request. Roll back by reverting.

## Open Questions

1. Should the first screenshots wait for the admin UI redesign (#19), since it changes every page? Default: no. Take them from `main` when this merges; #19 then updates them under the new rule. **Answered 2026-12-11: yes, wait.** The owner chose to build this after #19 merges, so the first screenshots show the redesigned pages.
2. Dark-theme or phone screenshots in the guide? Default: light, desktop only.
3. Should the graph map bug in the preview (one node drawn at full canvas size) get its own fix item? Default: yes, a small fix outside this change.
