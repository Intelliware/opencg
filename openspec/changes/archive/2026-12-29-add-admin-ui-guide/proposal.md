Roadmap item: [`add-admin-ui-guide`](../../../ROADMAP.md#add-admin-ui-guide)

## Why

Roadmap item `add-admin-ui-guide` (Now band), from the owner's request of 2026-12-11:

> Let's now update the Read-me with screenshots of the user interfaces under a new section. This really does show some of the capabilities of the platform. Let's make it a rule that as the admin ui changes, the guide for this also changes (potentially in a separate readme).

The README describes the admin UI as a table of routes. Someone deciding whether to use openCG never sees the audit trail of a query, the knowledge graph or an entity's lineage, which are the things that set openCG apart from a plain RAG setup. Screenshots show that in seconds.

Screenshots go stale quickly, and the admin UI is changing fast: seven open proposals redesign or extend it. Hand-taken pictures would be wrong within weeks. So the change needs two parts: a repeatable way to take the screenshots, and a rule, checked in CI, that a pull request changing the admin UI updates its guide.

A preview taken on 2026-12-11 from `main` against a dev stack shows why the screenshots must come from a script with fixed conditions, not from whatever stack is running:

- the "Unauthenticated mode" banner covers the top of every page in `none` mode;
- the graph map can draw a single node at full canvas size;
- a query page picked by hand returned a 404.

## What Changes

- **A new README section, `## See it in action`**, after `## Try the demo`: four to six screenshots, each with one line on what it shows (the overview, a query's audit trail, the knowledge graph, an entity with its lineage, semantic search). The `## Admin UI` section keeps a short summary and links to the full guide.
- **The existing guide, `docs/ADMIN_UI.md`, is extended, not duplicated.** It already covers the layout, the pages table, chat, the agent, the palette, shortcuts, themes and sign-in modes; all of that stays. It gains a screenshot and a short "what you can do there" section for each page, including role differences (what a reader sees compared with an admin). Its "The pages" table stays as the route index. The README's route table is replaced by a summary that links here, so each fact has one home.
- **`make screenshots`**, a Playwright script that signs in to the demo stack as a fixed persona and captures every page in the guide:
  - fixed conditions: a 1440 × 900 window at 2× scale, the light theme, reduced motion, and the pinned demo corpus;
  - pages and records chosen by title or query text, never by a raw ID, so the same script works on any fresh demo stack;
  - PNGs written to `docs/images/admin-ui/`, overwriting the old ones, each at most 600 KB.

  It runs on demand, not in CI, because it needs the demo corpus and a signed-in stack.
- **The rule**, in the agent guides (`AGENTS.md` and its three copies), `CONTRIBUTING.md` and the pull request template: a pull request that changes what an admin UI page shows or does updates `docs/ADMIN_UI.md` and reruns `make screenshots` in the same pull request.
- **A CI check, `scripts/check-ui-guide.py`**, run in the `static` job on pull requests. It fails when the diff against the base branch changes admin UI pages or components (`services/admin-ui/src/app/**` or `src/components/**`, excluding `src/app/api/**` route handlers, tests and stories) but neither `docs/ADMIN_UI.md` nor `docs/images/admin-ui/`. A commit with the trailer `UI-guide: unchanged (<reason>)` waives the UI files changed by the branch's own commits up to that commit, for refactors that change nothing visible; later UI changes need a guide update or a new waiver.
- **`docs/STYLE.md` and `scripts/check-docs.py`**: the README outline gains `See it in action`, and image size is checked for `docs/images/`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `release-readiness`: new requirements for the admin UI guide, its screenshot script, and the CI check that keeps them current.

## Impact

- **New files:** `docs/images/admin-ui/*.png`, `services/admin-ui/playwright.screenshots.config.ts`, `services/admin-ui/e2e/screenshots/capture.ts`, `scripts/check-ui-guide.py` and its tests.
- **Changed:** `docs/ADMIN_UI.md` (extended), `README.md` (no new Documentation row: it already lists `docs/ADMIN_UI.md`), `docs/STYLE.md`, `scripts/check-docs.py`, `Makefile` (`screenshots`, and `check-ui-guide` in `ci-static`), `.github/workflows/ci.yml` (the check, with the base branch fetched), `.github/pull_request_template.md`, `CONTRIBUTING.md`, and the four agent guides.
- **Other pull requests:** every open admin UI pull request that lands after this one must update the guide. That includes the redesign (#19), the page redesigns (#34, #35 and #36), the ontology screens (#26), the answer sandbox (#29), entity descriptions (#37) and document understanding (#48). If the redesign (#19) merges first, the first screenshots show the redesigned UI.
- **Repository size:** about ten PNGs at up to 600 KB each, replaced (not added) on each update.
- **Benchmark:** none.
