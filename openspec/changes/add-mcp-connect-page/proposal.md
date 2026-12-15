Roadmap item: [`add-mcp-connect-page`](../../../ROADMAP.md#add-mcp-connect-page)

## Why

Roadmap item `add-mcp-connect-page` (Next band). It sits outside the Now programme (the benchmark) because the owner asked for it on 2026-12-13: connecting an AI tool is the first thing a new user of a deployment does, and the admin UI is where they land.

Today the admin UI covers it in one section of `/help` (`redesign-admin-ui`, D9a):

1. **Three clients only.** Claude Code, Claude Desktop through `mcp-remote`, and Cursor. Nothing for claude.ai, Claude Desktop's own connectors, VS Code or other MCP clients.
2. **One variant per client.** The section shows the self-registering form. Where the identity provider refuses self-registration (the bundled Keycloak outside `dev` and `test`, Entra ID, a locked-down IdP), every client needs a client ID and a fixed callback port, and the user has to find those forms in `docs/MCP.md`.
3. **No sense of the deployment.** It doesn't say that an open-mode stack is local-only, that `dev` can use an API key instead, or that claude.ai can't reach an `http://localhost` address.
4. **The full steps are out of reach.** `docs/MCP.md` has them, but the admin UI image ships no `docs/` and may run air-gapped, so the in-app guidance can only link to GitHub.

## What Changes

- **A `/connect` page, "Connect an AI tool".** It opens with this deployment's MCP endpoint (from `OPENCG__MCP__PUBLIC_URL`) and a copy button, or says how to find it when the variable is unset, then a short explanation of what connecting does.
- **One tab per client:** Claude Code, Claude Desktop, Cursor, VS Code, claude.ai, ChatGPT, and "Other clients". Each tab has numbered steps, the configuration with the endpoint filled in and a copy button, where the file lives on each operating system, and how to check that it worked. The open tab is `?client=<id>` in the URL, so a link can point a colleague at their tool.
- **One-click install.** The owner asked for "a one click install into claude AI, chat gpt, even vscode". Where a client has an install link, its tab leads with a button that opens the client with openCG filled in: "Add to Claude" (claude.ai's prefilled Add custom connector dialog, which Claude Desktop's connectors share), "Install in VS Code" and "Install in VS Code Insiders" (`vscode:mcp/install`), and "Add to Cursor" (Cursor's install deeplink). ChatGPT has no install link, so its button opens ChatGPT's plugins page with the name and URL beside it to copy. Each client still asks the user to confirm, and the buttons carry no secret. Buttons are disabled, with the reason, where the client can't reach the endpoint (claude.ai and ChatGPT need public HTTPS).
- **Steps that follow the deployment.** In open mode (`OPENCG__AUTH__MODE=none`) the page says the stack must stay on this machine, skips sign-in, and offers a dev API key header when `OPENCG__ENVIRONMENT=dev`. In signed-in mode each client gets its sign-in step.
- **Client-ID variants filled in for you.** A "My administrator gave me a client ID" section takes a client ID and a callback port and rewrites every snippet in the browser; nothing is sent anywhere. It starts open outside `dev` and `test`, where self-registration is normally refused. It names each client's redirect URI, so the user can check it with their administrator.
- **claude.ai checked against the address.** When the endpoint isn't `https://` on a public host, the claude.ai tab says claude.ai can't reach it and why, before any steps.
- **Reachable everywhere a page is.** A "Connect" link in the sidebar after Ingestion, "Go to Connect" in the palette, a `G` then `C` shortcut, and a link from `/help`, whose connect section shrinks to the endpoint and that link (one home per fact).
- **Docs.** `docs/ADMIN_UI.md` lists the page; `docs/MCP.md` gains VS Code and points readers of a running stack to the page.

No pipeline, MCP server, identity or policy change, and no new dependency.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `admin-ui`: adds the connection page, its one-click install buttons, its per-client and per-mode instructions, client-ID fields and the public-address check for claude.ai and ChatGPT, and the ways to reach it.

## Impact

- **Admin UI:** new `src/app/connect/` (page, `loading.tsx`, tests), `src/lib/mcp-clients.ts` (snippet builders for each client, mode and client ID), new components `McpClientTabs`, `CodeSnippet`, `InstallButton` and `ClientIdFields` with stories, and edits to `src/lib/nav.ts`, `src/lib/pages.ts`, `src/lib/commands.ts`, `src/lib/shortcuts.ts`, `src/app/help/page.tsx`, the e2e route list and the hydration-stress routes.
- **Specs:** the sidebar, palette and shortcut requirements this change extends belong to `redesign-admin-ui`, which is not archived yet. This change adds a requirement for reaching the page now, and turns it into MODIFIED deltas of those requirements once `redesign-admin-ui` is archived (task 6.2), as `redesign-admin-graph-and-vectors` does for the palette.
- **Docs:** `docs/ADMIN_UI.md`, `docs/MCP.md`, `CHANGELOG.md`.
- **Neighbours:** `add-preregistered-mcp-clients` (Next) ships disabled clients in the realm; once it lands, the page can name their client IDs. Until then the client-ID fields stay free text. Nothing here pre-empts it.
