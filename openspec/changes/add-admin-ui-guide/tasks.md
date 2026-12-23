## 1. Roadmap and approval

- [x] 1.1 Add `add-admin-ui-guide` to the Now band of `ROADMAP.md`, Status `proposed`, Owner `emphilip`; `make check-roadmap` passes
- [x] 1.2 Owner approves the proposal; set the item to `in-progress`; record the answers to the open questions. The item is now `in-progress` and #19 merged 2026-12-11. Approved 2026-12-11 (owner: "Approve, but wait for the redesign"): open question 1 is answered **yes**, so implementation starts after `redesign-admin-ui` (#19) merges and the first screenshots show the new UI; the other open questions take the defaults in design.md.

## 2. Screenshot script

- [x] 2.1 `services/admin-ui/playwright.screenshots.config.ts` with the fixed conditions (D2), separate from the e2e config
- [x] 2.2 `e2e/screenshots/capture.ts`: sign in as `alice` (and `bob` for the reader shots), create the fixed query through the pipeline, find records by content, wait for ready markers, capture each page, fail on error, not-found or the unauthenticated banner
- [x] 2.3 `Makefile`: `screenshots` target, documented in `make help`, that checks the demo stack is up and the corpus is loaded first
- [x] 2.4 Run it on a fresh demo stack; commit `docs/images/admin-ui/*.png`; confirm each is at most 600 KB

## 3. Guide and README

- [ ] 3.1 Extend `docs/ADMIN_UI.md`, keeping its existing sections: add per page a screenshot, purpose, actions and role differences; keep "The pages" table as the route index; remove the README's route table
- [ ] 3.2 README: `## See it in action` after `## Try the demo`, four to six screenshots with alt text and one line each, noting the data is synthetic; `## Admin UI` shortened to a summary and a link
- [x] 3.3 `docs/STYLE.md` outline and `scripts/check-docs.py` `README_SECTIONS` gain the section; image size check for `docs/images/`; tests in `scripts/tests/`
- [ ] 3.4 README's existing Documentation row for `docs/ADMIN_UI.md` updated if its description changes (no new row); `make check-docs` passes

## 4. The rule and its check

- [x] 4.1 `scripts/check-ui-guide.py` (D3) with tests: UI change without guide (fail), with guide (pass), tests and stories only (pass), waiver trailer with reason (pass), route handlers under `src/app/api/` only (pass), waiver without reason (fail), waiver commit followed by a later commit that edits a page with no guide change (fail, names the file), merged-in base commits never counted
- [x] 4.2 `Makefile`: `check-ui-guide` (`BASE=` defaulting to `origin/development`; CI passes the pull request's base ref); CI `static` job step on `pull_request` with `fetch-depth: 0`
- [x] 4.3 The rule in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md` (identical; `make check-agent-guides`), in `CONTRIBUTING.md` and in `.github/pull_request_template.md`

## 5. Verify and ship

- [ ] 5.1 `make ci-static` passes; this pull request passes its own check
- [ ] 5.2 `openspec validate add-admin-ui-guide --strict`; pull request with green checks and one approving review
- [ ] 5.3 `openspec archive add-admin-ui-guide` and delete its `ROADMAP.md` item in the same pull request
