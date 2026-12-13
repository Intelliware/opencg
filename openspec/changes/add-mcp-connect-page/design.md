## Context

`/help` (from `redesign-admin-ui`, D9a) renders a "Connect an AI tool" section on the server from `OPENCG__MCP__PUBLIC_URL` (`mcpEndpoint()` in `src/lib/mcp.ts`) and `authMode()`. It works without internet access, because the admin UI image ships no `docs/`. `docs/MCP.md` holds the full matrix: open and signed-in modes, the dev API key, client IDs with fixed callback ports for Claude Code, Cursor and `mcp-remote`, Claude Desktop's connectors, claude.ai, and the Docker stdio route.

The admin UI already knows everything the page needs at render time: the MCP public URL, `OPENCG__AUTH__MODE` and `OPENCG__ENVIRONMENT`. It needs no new route and no call to the MCP server.

## Goals / Non-Goals

**Goals:** one page, inside the admin UI, from which a user of any common MCP client can connect to this deployment without opening the docs; instructions that match the deployment; copyable snippets with the real endpoint.

**Non-goals:** registering clients for the user (that is `add-preregistered-mcp-clients` and the IdP's job); checking a client's connection from the page; the Docker stdio route, which needs the compose network name and suits developers who have the docs; per-persona demo API keys (`docs/DEMO.md` keeps those).

## Decisions

### D1. A page at `/connect`, linked from the sidebar

The page is `/connect`, titled "Connect an AI tool", and the sidebar gains "Connect" (lucide `Plug`) after Ingestion in the Operate group, with `G` then `C`. Connecting is a first-run task that a new user looks for, so it belongs where the pages are, not only behind Help.

*Alternatives:* **only as a `/help` section** (today; too small for six clients and their variants); **a Help-like page outside the sidebar**, reached from Help, the user menu, the palette and `G C` (keeps the sidebar at six pages, but hides the page from the people who need it first; see Open Question 1).

### D2. Snippets come from one pure module

`src/lib/mcp-clients.ts` exports the client list (id, name, config file locations, redirect URI form) and a `snippet(client, { endpoint, mode, environment, clientId, port, apiKey })` function per client that returns the command or JSON. The page and its tests use the same functions, so each mode and variant is one unit test, and the text matches `docs/MCP.md` (the tests pin the documented forms). Placeholders stay visible as `<client-id>` and `<port>` until the user fills them.

### D3. Rendered on the server; client-ID fields in the browser only

The page is a server component, like `/help`, so it works offline and needs no client fetch. `McpClientTabs`, `InstallButton` and `ClientIdFields` are small client components. The fields hold the client ID and callback port in React state only. They are not in the URL, not stored and not sent, because a client ID can identify a tenant's IdP setup. Every snippet rerenders as the user types.

The section starts open when `OPENCG__ENVIRONMENT` is neither `dev` nor `test`: there the bundled Keycloak refuses self-registration, and other IdPs usually do. In `dev` and `test` it starts closed with a line saying when it's needed (a `403` from `/clients-registrations/`).

### D4. Tabs in the URL

Radix Tabs (as `GraphTabs` will use), manual activation, with `?client=<id>` updated by `replaceState` so switching tabs adds no history. An unknown `client` falls back to Claude Code. The tab list scrolls sideways at 360 px rather than widening the page.

### D5. What each tab says

| Client | Self-registering form | Client-ID form | Sign-in step (oidc) |
|---|---|---|---|
| Claude Code | `claude mcp add --transport http opencg <url>` | `--client-id <id> --callback-port <port>`, redirect `http://localhost:<port>/callback` | `/mcp` → opencg → Authenticate |
| Claude Desktop | `mcp-remote` entry in `claude_desktop_config.json`; connectors point to the claude.ai tab | `mcp-remote <url> <port> --transport http-only --static-oauth-client-info`, redirect `http://localhost:<port>/oauth/callback` | browser opens on first connect |
| Cursor | `{ "mcpServers": { "opencg": { "url": … } } }` in `.cursor/mcp.json` or `~/.cursor/mcp.json` | `auth.CLIENT_ID`, redirect `http://localhost:8787/callback` | Cursor prompts |
| VS Code | `{ "servers": { "opencg": { "type": "http", "url": … } } }` in `.vscode/mcp.json` or the user profile's `mcp.json` | `"oauth": { "clientId": <id> }` in the entry (also carried by the install link), redirects `http://127.0.0.1:33418/` and `https://vscode.dev/redirect` | VS Code prompts |
| claude.ai | Settings → Connectors → Add custom connector with `<url>` | always a confidential client from the administrator (ID and secret), redirect `https://claude.ai/api/mcp/auth_callback` | claude.ai redirects to the IdP |
| ChatGPT | Plugins → + → Add custom MCP server, name and `<url>`, OAuth | a client from the administrator, entered as the plugin's OAuth client credentials | ChatGPT redirects to the IdP |
| Other clients | Streamable HTTP at `<url>`; OAuth protected-resource metadata at `/.well-known/oauth-protected-resource` | the client's own client-ID setting | per client |

In open mode the sign-in steps are dropped and, when `OPENCG__ENVIRONMENT=dev`, each snippet that takes headers gets an optional `Authorization: Bearer <api-key>` variant with `make api-key NAME=<name>`. The VS Code entries follow VS Code's documented `mcp.json` format; task 2.1 checks them against its current documentation before they ship.

### D6. claude.ai, ChatGPT and the address

claude.ai and ChatGPT run sign-in and every call from their own servers, so they need an `https://` endpoint on a host the internet can reach. The tab checks the endpoint: `http://`, `localhost`, a loopback or private address, or no endpoint shows "claude.ai can't reach this address" (or ChatGPT) with the two settings to change (`OPENCG__MCP__PUBLIC_URL`, and `OPENCG__KEYCLOAK__PUBLIC_URL` with the bundled Keycloak), before the steps. It never says the address *is* reachable, only when it can't be.

### D9. One-click install links

The owner asked for one-click installs into claude.ai, ChatGPT and VS Code. Each tab leads with the client's own install mechanism, checked against vendor documentation on 2026-12-13:

| Client | Button | Link | Notes |
|---|---|---|---|
| claude.ai (and Claude Desktop's connectors) | Add to Claude | `https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=openCG&connectorUrl=<url>` | Prefills the dialog; claude.ai shows a notice and the user confirms. A client ID and secret, when needed, go in the dialog's OAuth settings. |
| VS Code | Install in VS Code · Install in VS Code Insiders | `vscode:mcp/install?<URL-encoded {"name":"opencg","type":"http","url":…}>` (`vscode-insiders:` for Insiders) | Opens VS Code's install screen for review. |
| Cursor | Add to Cursor | `cursor://anysphere.cursor-deeplink/mcp/install?name=opencg&config=<base64url {"url":…}>` | With a client ID filled in, the config carries `auth.CLIENT_ID`. |
| ChatGPT | Open ChatGPT Plugins | `https://chatgpt.com/plugins` | No install link exists; the name and URL sit beside the button with copy buttons, then three numbered steps. |

Claude Code (a terminal command) and Claude Desktop's local `mcp-remote` entry have no link; their tabs lead with the copyable command or entry.

**No third-party redirect.** VS Code and Cursor also offer `https://vscode.dev/redirect/…` and `https://cursor.com/install-mcp?…` wrappers for web pages. The page uses the `vscode:` and `cursor://` schemes directly, so a self-hosted deployment's MCP address isn't sent to Microsoft or Cursor just to reach the user's own editor. The claude.ai and ChatGPT links go only to the service the user is adding openCG to.

**No secret in a link.** Install links end up in browser history, so they carry only the server name, the endpoint and, for Cursor, a client ID (not a secret). The dev API key variant is never put in a link.

**Disabled with a reason.** When the endpoint isn't configured, every button is disabled with "Set `OPENCG__MCP__PUBLIC_URL` first". When it fails D6's check, Add to Claude and the ChatGPT button are disabled with the reason. A disabled button stays focusable and announces why.

*Alternatives:* **a Claude Desktop extension (`.mcpb`)** generated by the admin UI, wrapping `mcp-remote` (one double-click install, but it needs a zip writer, ships a third-party proxy and duplicates the claude.ai connector, which Desktop already shares); **the https redirect wrappers** (they leak the address to a third party, as above).

### D7. `/help` keeps the endpoint and a link

`/help`'s connect section shrinks to the endpoint (or the unset notice) and "Step-by-step instructions for your AI tool" linking to `/connect`. The Help and status requirement ("how to connect an AI tool over MCP") still holds through the link, so it isn't modified.

### D8. Gates and coverage

`/connect` joins `e2e/routes.ts` (axe in both themes, layout shift, 360 px and 1440 px), the hydration-stress list and the a11y exceptions check with no exception. Every new component has stories (each client tab in both modes, client-ID filled, claude.ai unreachable). A new `e2e/connect.spec.ts` covers the sidebar link, a tab in the URL, the copy button and the client-ID fields.

## Risks / Trade-offs

- **[Client configuration formats drift]** → the snippets live in one module with tests, `docs/MCP.md` documents the same forms, and each tab says which client version it was written against.
- **[A seventh sidebar link]** → the redesigned sidebar was sized for six; the e2e width and layout checks cover the extra row, and Open Question 1 offers the Help-like placement.
- **[Requirements owned by an unarchived change]** → reaching the page is an ADDED requirement until `redesign-admin-ui` is archived, then becomes MODIFIED deltas of its sidebar, palette and shortcut requirements (task 6.2).

## Migration Plan

None: a new page and a smaller `/help` section. Existing links to `/help#connect` still land on the endpoint and the link to `/connect`.

## Open Questions

1. ~~Sidebar link or a Help-like page?~~ **Resolved 2026-12-13: the sidebar link** ("Sidebar page is fine").
2. Should the page also cover the Docker stdio route for open-mode stacks? **Default taken: no**, it stays in `docs/MCP.md`.
3. Once `add-preregistered-mcp-clients` lands, should the page fill in the pre-registered client IDs? **Default taken: decide in that change.**
