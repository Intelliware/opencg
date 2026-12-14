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

### Requirement: Reaching the connection page

The admin UI SHALL link to `/connect` from the sidebar, as "Connect" after Ingestion; from the command palette, as "Go to Connect" (found also by "MCP" and "AI tool"); with the `G` then `C` shortcut, listed wherever shortcuts are listed; and from `/help`, whose connect section MUST show the endpoint and a link to `/connect` instead of per-client instructions.

#### Scenario: From the sidebar and the keyboard

- **WHEN** a user clicks "Connect" in the sidebar, or presses `G` then `C`
- **THEN** the browser shows `/connect`

#### Scenario: From the help page

- **WHEN** a user opens `/help`
- **THEN** its connect section shows the MCP endpoint and a link to `/connect`, and no client's configuration

### Requirement: Connection page passes the gates

`/connect` SHALL pass the same checks as every route, with no entry in the accessibility exceptions file: axe (WCAG 2.2 A and AA) in both themes, no layout shift on load, no sideways scrolling at 360 px, and the hydration stress check. Each new component MUST have stories.

#### Scenario: Phone width

- **WHEN** `/connect` is opened at 360 px with the Claude Desktop tab selected
- **THEN** the page doesn't scroll sideways, and long snippets scroll inside their own box
