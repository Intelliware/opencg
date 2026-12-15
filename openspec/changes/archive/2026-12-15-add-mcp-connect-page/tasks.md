## 1. Roadmap and sequencing

- [x] 1.1 Add `add-mcp-connect-page` to `ROADMAP.md` (Next, `proposed`, Owner `emphilip`). Verify with `make check-roadmap` and `openspec validate add-mcp-connect-page --strict`
- [x] 1.2 On the owner's approval, set the item to `in-progress` and record the answers to the Open Questions in design.md. Verify with `make check-roadmap` Approved 2026-12-13 ("Sidebar page is fine"), with one-click installs added to the scope (design D9).

## 2. Snippets and components (admin UI)

- [x] 2.1 Add `src/lib/mcp-clients.ts`: the seven clients, their file locations and redirect URI forms, and a snippet builder per client for open and signed-in mode, the dev API key, and a client ID and port (design D2, D5). Check the VS Code and Claude Desktop forms against those clients' current documentation. Verify with a vitest per client, mode and variant that pins the forms in `docs/MCP.md`
- [x] 2.2 Add the claude.ai reachability check (`https://`, not localhost, loopback or private, configured) (design D6). Verify with a vitest table of endpoints
- [x] 2.2a Add the install links for claude.ai, VS Code, VS Code Insiders and Cursor, and ChatGPT's plugins page, with the client ID in Cursor's config and no secret in any link (design D9). Verify with a vitest per link that decodes it
- [x] 2.2b Add `InstallButton` (a link styled as a button; disabled with an announced reason) with stories (enabled, no endpoint, not public). Verify with vitest
- [x] 2.3 Add `CodeSnippet` (labelled, scrolls inside its box, copy button with a confirmation) with stories (short, long, copied). Verify with vitest
- [x] 2.4 Add `ClientIdFields` (client ID, callback port, open or closed by environment, browser state only) with stories (closed, open, filled) (design D3). Verify with a vitest that typing rewrites the snippets and calls no `fetch`
- [x] 2.5 Add `McpClientTabs` (Radix Tabs, manual activation, `?client=` by `replaceState`, scrolls sideways at 360 px) with stories for each client in both modes and claude.ai unreachable (design D4). Verify with vitest on arrow keys, the URL and an unknown client

## 3. The page and how to reach it (admin UI)

- [x] 3.1 Add `src/app/connect/page.tsx` and `loading.tsx`, with its `PAGES` entry: endpoint card or unset notice, the mode notice, the client-ID fields and the tabs. Verify with page vitests for open mode in dev, signed-in mode in production, no endpoint, and `?client=claudeai` with a local endpoint
- [x] 3.2 Add "Connect" to the sidebar after Ingestion (`Plug`, `G` then `C`) in `src/lib/nav.ts`, the palette's go-to command and the shortcut list, the shortcuts dialog, `/help` and `docs/ADMIN_UI.md` (design D1). Verify with the commands, shortcuts and shortcuts-docs vitests
- [x] 3.3 Shrink `/help`'s connect section to the endpoint and a link to `/connect` (design D7). Verify with `help/page.test.tsx`

## 4. Gates

- [x] 4.1 Add `/connect` to `e2e/routes.ts` and the hydration-stress routes; add `e2e/connect.spec.ts` for the sidebar link, `?client=`, the copy button and the client-ID fields (design D8). Verify with `make e2e`
- [x] 4.2 Run `make storybook-a11y` and the full `make hydration-stress`. Verify both pass with no new exception
- [x] 4.3 Run `make smoke` and `make e2e` against the live stack in `oidc` and `none` modes. Verify both are green

## 5. Documentation

- [x] 5.1 `docs/ADMIN_UI.md`: the page in the pages table and the shortcuts; `docs/MCP.md`: VS Code under signed-in mode, and a pointer to `/connect` for users of a running stack. Verify with `make check-docs`
- [x] 5.2 Add the change to `CHANGELOG.md`. Verify with `make check-docs`

## 6. Archive

- [ ] 6.1 Get the owner's acceptance of a walkthrough of the page in both modes and both themes, at 1440 px and 360 px
- [x] 6.2 After `redesign-admin-ui` is archived, turn "Reaching the connection page" into MODIFIED deltas of "App shell with sidebar navigation", "Every primary action is in the command palette" and "Documented keyboard shortcuts". Verify with `openspec validate add-mcp-connect-page --strict` (Done: "Reaching the connection page" became MODIFIED blocks of "App shell with sidebar navigation", "Every primary action is in the command palette" and "Documented keyboard shortcuts", plus "Help and status page" for its `/help` clause; `openspec validate add-mcp-connect-page --strict` passes.)
- [x] 6.3 Run `openspec archive add-mcp-connect-page` and delete the item from `ROADMAP.md` in the same pull request. Verify with `make check-roadmap` (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 6.1 Owner walkthrough in both modes and themes, at 1440 px and 360 px | Carried to roadmap `run-live-stack-checks` |
| 6.2 MODIFIED deltas after `redesign-admin-ui`'s archive | "Reaching the connection page" became MODIFIED blocks of "App shell with sidebar navigation", "Every primary action is in the command palette" and "Documented keyboard shortcuts", plus "Help and status page" for its `/help` clause; `openspec validate add-mcp-connect-page --strict` passes |
| 6.3 Archive | Done |
