## ADDED Requirements

### Requirement: MCP connection page

The admin UI SHALL serve `/connect`, titled "Connect an AI tool", which works without internet access and shows this deployment's MCP endpoint with a copy button, then instructions for Claude Code, Claude Desktop, Cursor, VS Code, claude.ai, ChatGPT and other MCP clients. Each client's instructions MUST include its configuration with the endpoint filled in and a copy button, where its configuration file lives, and how to check that it connected.

#### Scenario: Endpoint filled in

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is `https://mcp.example.com` and a user opens `/connect?client=cursor`
- **THEN** the page shows `https://mcp.example.com/mcp` with a copy button
- **AND** the Cursor tab shows `{ "mcpServers": { "opencg": { "url": "https://mcp.example.com/mcp" } } }` with a copy button

#### Scenario: No endpoint configured

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is unset
- **THEN** the page says the admin UI hasn't been told the MCP server's address, names the setting, and shows the snippets with `<mcp-url>` in its place

### Requirement: One-click install from the connection page

The connection page SHALL lead each client that has an install link with a button that opens the client with openCG filled in: "Add to Claude" (claude.ai's add-custom-connector link), "Install in VS Code" and "Install in VS Code Insiders" (`mcp/install` links), and "Add to Cursor" (Cursor's `mcp/install` deeplink). ChatGPT's tab SHALL open `https://chatgpt.com/plugins` with the name and endpoint beside it to copy.

#### Scenario: Install in VS Code

- **WHEN** the endpoint is `https://mcp.example.com/mcp` and a user opens the VS Code tab
- **THEN** "Install in VS Code" links to `vscode:mcp/install?` followed by the URL-encoded `{"name":"opencg","type":"http","url":"https://mcp.example.com/mcp"}`

#### Scenario: Add to Claude

- **WHEN** the endpoint is `https://mcp.example.com/mcp` and a user opens the claude.ai tab
- **THEN** "Add to Claude" links to `https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=openCG&connectorUrl=https%3A%2F%2Fmcp.example.com%2Fmcp`

#### Scenario: Not reachable from the cloud

- **WHEN** the endpoint is `http://localhost:8181/mcp`
- **THEN** "Add to Claude" and the ChatGPT button are disabled and say the address isn't public HTTPS, while "Install in VS Code" and "Add to Cursor" stay enabled

### Requirement: Install links are safe to follow

Install links SHALL use the clients' own schemes, not third-party redirect pages, and MUST NOT carry a secret. A button MUST be disabled, with the reason announced, when the endpoint isn't configured, and for claude.ai and ChatGPT when the endpoint isn't public HTTPS.

#### Scenario: No endpoint

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is unset
- **THEN** every install button is disabled and says to set `OPENCG__MCP__PUBLIC_URL` first

#### Scenario: Dev API key stays out of links

- **WHEN** the page offers the dev API key variant in open mode
- **THEN** no install link contains an `Authorization` header or a key

### Requirement: Connection instructions follow the sign-in mode

The connection page SHALL match the deployment's `OPENCG__AUTH__MODE` and `OPENCG__ENVIRONMENT`. In `none` mode it MUST say the stack must stay on this machine and MUST NOT show sign-in steps; with `OPENCG__ENVIRONMENT=dev` it MUST offer the API key header. In `oidc` mode each client MUST show its sign-in step.

#### Scenario: Open mode

- **WHEN** the admin UI runs with `OPENCG__AUTH__MODE=none` and `OPENCG__ENVIRONMENT=dev`
- **THEN** the page warns that the stack is unauthenticated and local-only, shows no sign-in step, and offers `make api-key` with an `Authorization: Bearer <api-key>` variant

#### Scenario: Signed-in mode

- **WHEN** the admin UI runs with `OPENCG__AUTH__MODE=oidc` and a user opens the Claude Code tab
- **THEN** the steps end with running `/mcp`, choosing opencg → Authenticate, and signing in

### Requirement: Client ID variants on the connection page

The connection page SHALL offer fields for a client ID and a callback port that rewrite every client's configuration in the browser, and SHALL name each client's redirect URI. The values MUST NOT leave the browser: not in the URL, not stored and not sent. The fields MUST start open when `OPENCG__ENVIRONMENT` is neither `dev` nor `test`.

#### Scenario: Filling in a client ID

- **WHEN** a user enters client ID `opencg-claude-code` and port `33418`
- **THEN** the Claude Code command reads `claude mcp add --transport http --client-id opencg-claude-code --callback-port 33418 opencg <endpoint>`, the redirect URI reads `http://localhost:33418/callback`, and no request carries either value

#### Scenario: Production starts with the fields open

- **WHEN** the admin UI runs with `OPENCG__ENVIRONMENT=production`
- **THEN** the client ID section is open when the page loads

### Requirement: Cloud clients need a public HTTPS endpoint

The claude.ai and ChatGPT instructions SHALL say, before any steps, that the client can't reach the endpoint when it is not `https://`, is `localhost` or a loopback or private address, or is not configured, and SHALL name the settings to change. In `oidc` mode their instructions MUST say a client from the administrator is needed.

#### Scenario: Local endpoint

- **WHEN** the endpoint is `http://localhost:8181/mcp` and a user opens the claude.ai tab
- **THEN** the tab says claude.ai can't reach this address and names `OPENCG__MCP__PUBLIC_URL`

### Requirement: Connection page client in the URL

The connection page's client tabs SHALL be a keyboard-accessible tab list whose selected client is `?client=<id>` in the URL, updated without adding history. An unknown or missing `client` MUST select Claude Code.

#### Scenario: A link to one client

- **WHEN** a user opens `/connect?client=vscode`
- **THEN** the VS Code tab is selected, and choosing the Cursor tab changes the URL to `/connect?client=cursor` without a new history entry

### Requirement: Connection page passes the gates

`/connect` SHALL pass the same checks as every route, with no entry in the accessibility exceptions file: axe (WCAG 2.2 A and AA) in both themes, no layout shift on load, no sideways scrolling at 360 px, and the hydration stress check. Each new component MUST have stories.

#### Scenario: Phone width

- **WHEN** `/connect` is opened at 360 px with the Claude Desktop tab selected
- **THEN** the page doesn't scroll sideways, and long snippets scroll inside their own box

## MODIFIED Requirements

### Requirement: App shell with sidebar navigation

The admin UI SHALL present a persistent left sidebar with the openCG logo and name, a control that opens the command palette, navigation links in the order **Overview, Graph, Vectors, Entities, Queries, Ingestion, Connect**, each with a lucide icon, an active-route highlight and a shortcut hint, and the user menu. The sidebar SHALL collapse to an icon rail on request and become a drawer on narrow viewports.

#### Scenario: Navigation links appear in the defined order

- **WHEN** the sidebar renders
- **THEN** its navigation links appear top-to-bottom as Overview, Graph, Vectors, Entities, Queries, Ingestion, Connect

#### Scenario: Active route is highlighted

- **WHEN** an operator is on `/entities`
- **THEN** the sidebar renders the Entities item in its active state and all other items in their inactive state

#### Scenario: Sidebar collapses on narrow viewports

- **WHEN** the viewport is narrower than the configured breakpoint
- **THEN** the sidebar is hidden behind a menu button that opens it as a drawer

#### Scenario: Collapsed rail keeps names and survives reload

- **WHEN** an operator at 1440 px wide presses `[` and then reloads the page
- **THEN** the sidebar is still an icon rail, each link keeps its page name as its accessible name and tooltip, the content starts beside the 52 px rail with no gap, and the page logs no hydration warning

#### Scenario: Collapse does not apply to the phone drawer

- **WHEN** an operator who collapsed the sidebar on a desktop opens the admin UI at 360 px wide and opens the menu
- **THEN** the drawer shows every link with its label, and the content uses the full width

#### Scenario: Product identity

- **WHEN** any route renders
- **THEN** the sidebar shows the openCG logo and the name "openCG"

#### Scenario: Connect is reached from the sidebar

- **WHEN** a user clicks "Connect" in the sidebar
- **THEN** the browser shows `/connect`

### Requirement: Every primary action is in the command palette

The palette SHALL offer, from one command registry: go to each of the six pages, to Connect ("Go to Connect", found also by "MCP" and "AI tool") and to Help and status, search vectors for the typed text, find a concept by the typed text, start a git ingestion run, switch theme to light, dark or system, collapse or expand the sidebar, show keyboard shortcuts, and sign out in `oidc` mode. Page actions such as tombstone, promote and merge are added by the follow-up page redesigns.

#### Scenario: Registry covers navigation and declared actions

- **WHEN** the command registry unit test runs
- **THEN** every sidebar navigation item and every action listed in this requirement has a command
- **AND** the test fails naming any listed action without a command

#### Scenario: Hand-off commands carry the typed text

- **WHEN** a user types `fee schedule` in the palette and runs "Search vectors for “fee schedule”"
- **THEN** the browser opens `/vectors?q=fee%20schedule` and the vector search runs for that text without another click
- **AND** the results are part of the page's first render, so nothing moves after it loads

#### Scenario: A second hand-off while on the vector page

- **WHEN** a user on `/vectors?q=fee%20schedule` runs "Search vectors for “card limits”" from the palette
- **THEN** the page shows the results for `card limits`, not the previous query's

#### Scenario: A repeated hand-off replaces a search typed since

- **WHEN** a user on `/vectors?q=fee%20schedule` searches for `card limits` in the page's form, so the URL keeps `?q=fee%20schedule`, and then runs "Search vectors for “fee schedule”" from the palette
- **THEN** the form shows `fee schedule` and its results, not `card limits`

#### Scenario: A hand-off link from another site does not search

- **WHEN** the browser opens `/vectors?q=fee%20schedule` from a page on another origin, including a sibling subdomain or another localhost port, or sends no `Sec-Fetch-Site` header
- **THEN** the page fills in the search field and says the search hasn't run, and no embedding or vector search request is made until the user presses Search
- **AND** opening the same URL from the admin UI, the address bar or a bookmark runs the search as above

#### Scenario: Find a concept by name

- **WHEN** a user types `catalogue` in the palette and runs "Find concept “catalogue”"
- **THEN** the browser opens `/graph?tab=concepts&search=catalogue`

#### Scenario: Start an ingestion run

- **WHEN** a user runs "Start a git ingestion run" from another page, or while already on `/ingestion`
- **THEN** `/ingestion` shows with the repository URL field of the Run-now form focused, and focus is not returned to the control that opened the palette

#### Scenario: Mode-specific commands

- **WHEN** the auth mode is `none`
- **THEN** the palette lists no "Sign out" command
- **AND** in `oidc` mode it does, and running it signs the user out exactly as the user menu's Sign out does

#### Scenario: Connect is found by what it is for

- **WHEN** a user types `MCP` or `AI tool` in the palette
- **THEN** "Go to Connect" is listed, and running it opens `/connect`

### Requirement: Documented keyboard shortcuts

The admin UI SHALL provide these shortcuts: `G` then `O`, `G`, `V`, `E`, `Q`, `I`, `C` or `H` to go to Overview, Graph, Vectors, Entities, Queries, Ingestion, Connect or Help; `/` to focus the page's search field; `[` to collapse or expand the sidebar; `?` to open a shortcuts dialog; and `Esc` to close the open overlay. The dialog, the help page, palette hints and `docs/ADMIN_UI.md` MUST list the same shortcuts.

#### Scenario: Go-to sequence navigates

- **WHEN** a user on `/` with focus outside any field presses `G` and then `E` within one second
- **THEN** the browser navigates to `/entities`

#### Scenario: Slash focuses the page search

- **WHEN** a user on `/vectors` presses `/`
- **THEN** the vector search field is focused and no `/` is typed into it
- **AND** on `/graph` with no `tab` parameter, `/` focuses the map's concept search

#### Scenario: Shortcuts dialog lists every shortcut

- **WHEN** a user presses `?`
- **THEN** a dialog lists every shortcut in the shortcut map with its keys and effect

#### Scenario: The shortcuts dialog fits a short viewport

- **WHEN** the shortcuts dialog opens on a landscape phone or at high zoom, where its content is taller than the viewport
- **THEN** the dialog is no taller than the viewport and scrolls inside itself, so its Close button and the single-key switch can be reached

#### Scenario: Documentation matches the shortcut map

- **WHEN** the shortcut documentation unit test runs
- **THEN** the keyboard shortcut table in `docs/ADMIN_UI.md` lists exactly the shortcuts in the shortcut map

#### Scenario: Go-to sequence reaches Connect

- **WHEN** a user with focus outside any field presses `G` and then `C` within one second
- **THEN** the browser navigates to `/connect`

### Requirement: Help and status page

The admin UI SHALL serve `/help`, which works without internet access and shows whether the pipeline and ingestion services are answering, where AI tools connect over MCP (the MCP endpoint when `OPENCG__MCP__PUBLIC_URL` is set, and a link to `/connect` for each client's set-up), and every keyboard shortcut. In-app guidance MUST link to this page rather than to repository documents the admin UI cannot serve.

#### Scenario: Service status

- **WHEN** ingestion is stopped and a user opens `/help`
- **THEN** the pipeline shows as answering and ingestion as not answering

#### Scenario: MCP connection details

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is `http://localhost:8181` or `http://localhost:8181/` and a user opens `/help#connect`
- **THEN** the page shows `http://localhost:8181/mcp`, the Streamable HTTP endpoint, with a copy control and a link to `/connect`, and no client's configuration
- **AND** when the setting is unset, the page says where to find the URL instead

#### Scenario: Guidance links stay inside the app

- **WHEN** the error state and the not-found state render
- **THEN** their guidance links point to `/help` or other admin UI routes, and any link to hosted documentation is marked as external
