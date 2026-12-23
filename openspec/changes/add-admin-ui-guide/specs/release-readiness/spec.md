## ADDED Requirements

### Requirement: Admin UI guide

The repository SHALL have a single admin UI guide, `docs/ADMIN_UI.md`, describing each admin UI page with a screenshot, its purpose and what each role can do there, and the README SHALL have a `## See it in action` section, after `## Try the demo`, with screenshots of the main pages that link to the guide. Every screenshot MUST have alt text and MUST be at most 600 KB.

#### Scenario: README shows the UI

- **WHEN** a reader opens the README on GitHub
- **THEN** the `See it in action` section shows screenshots of at least the overview, a query's audit trail, the knowledge graph and an entity page
- **AND** each links to its section of `docs/ADMIN_UI.md`

#### Scenario: Oversized screenshot

- **WHEN** a PNG under `docs/images/` exceeds 600 KB
- **THEN** `make check-docs` fails naming the file

### Requirement: Reproducible screenshots

`make screenshots` SHALL regenerate every screenshot in `docs/images/admin-ui/` from a running demo stack, signed in through the bundled identity provider, in a fixed viewport, scale, theme, locale and time zone with reduced motion, choosing records by content rather than by ID. It MUST fail when a captured page shows an error state, a not-found page or the unauthenticated banner.

#### Scenario: Fresh demo stack

- **WHEN** a contributor runs `make demo-up && make demo-seed` on a fresh clone and then `make screenshots`
- **THEN** every screenshot in the guide is rewritten without editing the script

#### Scenario: Broken page

- **WHEN** a page renders a not-found page during capture
- **THEN** `make screenshots` exits non-zero naming that page

### Requirement: Admin UI changes update the guide

On pull requests, CI SHALL fail when the change modifies admin UI pages or components (`services/admin-ui/src/app/**` or `services/admin-ui/src/components/**`, excluding `services/admin-ui/src/app/api/**` route handlers, tests and stories) without changing `docs/ADMIN_UI.md` or `docs/images/admin-ui/`, unless a commit carries the trailer `UI-guide: unchanged (<reason>)`. The agent guides, `CONTRIBUTING.md` and the pull request template SHALL state this rule.

#### Scenario: UI change without a guide update

- **WHEN** a pull request edits `services/admin-ui/src/app/entities/page.tsx` and neither `docs/ADMIN_UI.md` nor any file under `docs/images/admin-ui/`
- **THEN** the `static` job fails and names the changed UI file

#### Scenario: Test-only change

- **WHEN** a pull request changes only `*.test.tsx` and `*.stories.tsx` files in the admin UI
- **THEN** the check passes

#### Scenario: Waived refactor

- **WHEN** a pull request renames a component with no visible change and a commit says `UI-guide: unchanged (rename only)`
- **THEN** the check passes and prints the reason

#### Scenario: Route handler only

- **WHEN** a pull request changes only `services/admin-ui/src/app/api/proxy/...`
- **THEN** the check passes

### Requirement: A waiver covers only earlier changes

A `UI-guide: unchanged (<reason>)` waiver SHALL cover only the UI files changed by the branch's own non-merge commits up to and including the most recent waiver commit. UI files changed by later commits MUST have a guide update or a new waiver, and commits brought in by merging the base branch SHALL never count.

#### Scenario: Edit after a waiver

- **WHEN** a commit says `UI-guide: unchanged (rename only)` and a later commit on the branch edits `services/admin-ui/src/app/entities/page.tsx` with no guide change
- **THEN** the check fails and names that file
