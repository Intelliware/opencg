# Connecting AI tools over MCP

This page shows every way to connect an AI tool to openCG through the [Model Context Protocol](https://modelcontextprotocol.io) (MCP): Claude Code, Claude Desktop, Cursor, claude.ai and any other MCP client. It also covers sign-in and which identity each request runs as. The README has the short version; this is the full one.

## How it works

The `opencg` MCP server is a thin front door to the retrieval pipeline. It speaks two transports:

- **stdio**: the client starts the server as a subprocess. The simplest option on one machine.
- **Streamable HTTP**: the client connects to `http://localhost:8181/mcp` by URL. Use it for signed-in access, for clients that prefer a URL, and for claude.ai.

Either way, the MCP server holds no data of its own. It calls the pipeline, which checks the caller's identity, asks OPA what that identity may see, and writes the audit row. Two people asking the same question can get different answers.

The stack must be running (`make up-d`) for any of this to work. If it is down, the client shows a connection error.

## Tools

| Tool | Status | What it does |
|---|---|---|
| `opencg/retrieve_for_context` | Live | Returns the catalogue fragments that best answer a question, within a token budget, with a `correlation_id` that links to the audit record |
| `opencg/traverse_graph` | Live | Walks named relationships out from a concept in the knowledge graph (confirmed edges by default) |
| `opencg/lookup_graph` | Live | Turns a concept name, or a document's ID, URI or front-matter `id`, into graph IDs, and lists the document's concepts and the links it declares |
| `opencg/search` | Planned | Lightweight search returning entity IDs and scores |
| `opencg/get_entity` | Planned | Fetches one entity by ID |
| `opencg/submit_feedback` | Live | Rates a retrieval of yours as useful, partly useful or not useful |

`opencg/search` and `opencg/get_entity` are planned: they are advertised but return `not_implemented_in_mvp`.

### What `retrieve_for_context` returns

The model reads only the fragments and the `correlation_id`. Token usage, latency and cost per stage go in the result's `_meta` field, under `opencg/usage`, with the context hash under `opencg/final_context_hash`. MCP clients don't pass `_meta` to the model, so telemetry costs no tokens. The same figures are in the audit record and the metrics.

The optional `filters` argument narrows the search. It takes two keys, each one value or a list:

- `source`: the connector, for example `git`;
- `classification`: for example `public` or `["public", "internal"]`.

Any other key is rejected with `invalid_arguments`. A filter can't widen access: the caller still sees only what their roles allow.

```json
{ "query": "What is the NSF fee?", "filters": { "classification": "public" } }
```

#### Superseded document versions

When a document replaces an older version, the tool leaves the older version out, so the model sees only the value in force now. A document says which versions it replaces in its front matter; see [Document versions](./OPERATIONS.md#document-versions) for how to declare them.

A fragment from a versioned document carries a `version` object, so the model can say which version answered. `status` is `current` or `superseded`, and the other fields are the document's own declarations. Fragments from other documents have no `version` key.

```json
{
  "version": {
    "document_id": "fee-schedule",
    "version": "1.5",
    "effective": "2026-09-01",
    "status": "current",
    "supersedes": ["fee-schedule-v1"],
    "superseded_by": []
  }
}
```

To see earlier versions, for a question about what changed, pass `"include_superseded": true`. Superseded fragments then come back too, marked `superseded` and ranked after every current fragment.

### Coverage: when the catalogue may not answer

Retrieval always returns its best fragments, even when none of them answers the question. When an operator turns on coverage (see [`OPERATIONS.md`](./OPERATIONS.md#answerability-coverage)), the result also carries a `coverage` object for the model to read. It says which words of the question appear in the returned fragments, so the model can say it can't find an answer instead of quoting a nearby figure.

Coverage looks only at the fragments you received, after access control and the token budget. It never reveals anything about documents you may not read, and it makes no model call. With coverage off, the result has no `coverage` key.

```json
{
  "correlation_id": "4d1c…",
  "fragments": ["…"],
  "coverage": {
    "level": "partial",
    "terms": [
      { "term": "Kestrel", "fragments": 0 },
      { "term": "fee", "fragments": 3 }
    ],
    "term_coverage": 0.5,
    "top_dense_score": 0.71,
    "note": "No fragment mentions \"Kestrel\". If the answer depends on them, say you cannot find it rather than give a nearby value."
  }
}
```

- `terms`: each content word of the question, as you typed it, with how many returned fragments contain it. Common words such as "what" or "the" are left out, and "fees" matches "fee".
- `term_coverage`: the share of those words found in at least one fragment, or `null` when the question has no content words.
- `top_dense_score`: the highest cosine similarity (from -1 to 1) among the fragments that came from semantic search, or `null` when none did.
- `level`, in this order of checks:
  - `none`: no fragments;
  - `weak`: fewer than half the words found, or `top_dense_score` below 0.5, or nothing to judge by (both values `null`);
  - `partial`: at least one word missing;
  - `strong`: every word found.

  An operator can change the two thresholds.
- `note`: one or two sentences of advice for the model, or `null` when the level is `strong`.

### Routing: when a database may answer

Some questions ask for figures held in a database, which documents don't contain. When an operator connects a structured-data server (see [`OPERATIONS.md`](./OPERATIONS.md#structured-data-routing)), a result whose coverage is weak or `none` for such a question can also carry a `routing` object. Only callers allowed to use that server see it. Without it, the result has no `routing` key.

In hint mode, `routing` names the server and the tool to ask. In forward mode, openCG has already asked the server as you, and its answer is in `result`:

```json
{
  "correlation_id": "4d1c…",
  "fragments": [],
  "coverage": { "level": "none", "note": "No fragments were returned for this question. …" },
  "routing": {
    "server": "auto-ontology",
    "tool": "ask",
    "description": "Deposits and lending data, queried with SQL",
    "status": "forwarded",
    "note": "openCG asked the structured-data server \"auto-ontology\" this question as you; its answer is in \"result\". …",
    "result": "1,204 accounts were opened in Q3.",
    "truncated": false
  }
}
```

- `status`: `suggested` (a hint: ask the server yourself), `forwarded` (its answer is in `result`), or `failed` (openCG couldn't get an answer; you may ask the server directly).
- `note`: advice for the model. After a forward, it says to answer from `result` and cite the server, because the coverage note judges only the document fragments.
- `result`: the server's text answer, or `null`. `truncated` is `true` when it was cut short.

The forwarded answer is not a fragment: it doesn't count against the token budget.

### Rating a retrieval with `submit_feedback`

Rate a retrieval when you know whether it helped. openCG records the rating and, in the background, turns many people's ratings into a usage score for each document. Pass the `correlation_id` that `retrieve_for_context` returned, and a `rating` of `useful`, `partially_useful` or `not_useful`. Optionally pass `entity_ids` to rate only some of the fragments (otherwise every returned fragment is rated, up to 200) and `notes` of up to 1,000 characters.

```json
{ "correlation_id": "c-1f2e", "rating": "not_useful", "entity_ids": ["<entity-id>"] }
```

The result is `{feedback_id, rated_entity_ids}`. You can rate only your own retrievals, and only the fragments you were given, so feedback never names a document you couldn't see. A correlation ID that is unknown, someone else's or older than `usage.feedback.max_age_hours` (168) returns `retrieval_not_found`; a fragment that retrieval didn't return returns `entity_not_in_retrieval`. Rating again adds a new rating; each person's latest one counts. Nothing returns ratings, notes or scores to any caller. See [Usage feedback](./OPERATIONS.md#usage-feedback).

### What `lookup_graph` returns

`traverse_graph` needs a `concept_id`, and `lookup_graph` is how an agent gets one. Pass `query` and, optionally, `limit` (1–50, default 10):

- a concept name or alias, such as `HELOC`, returns the matching concepts with their `concept_id`;
- a document reference returns that document: an `entity_id` or `source_uri` from a `retrieve_for_context` fragment, or the document's front-matter `id`.

Each document lists the concepts it contributes to and the links it declares in both directions: `refers_to` and `related_to` from its front matter, and `links_to` for relative Markdown links. A link appears only when the caller may read both documents. The result is the pipeline's [`GET /graph/lookup`](./API.md#knowledge-graph) response.

```json
{ "query": "heloc-methodology", "limit": 5 }
```

Set `OPENCG__MCP__GRAPH_LOOKUP=false` to hide the tool: it is then not listed, and a call to it is answered as for any unknown tool. Any value other than `true` or `false` stops the MCP server from starting.

## Local connection with Docker (stdio)

The portable option runs the **already-built compose image** on openCG's Docker network, so you don't need a local Node install, a build or absolute paths. It works in `none` auth mode, the `.env.example` default.

```bash
docker run -i --rm --network opencg_default \
  -e OPENCG__PIPELINE__URL=http://pipeline:8000 \
  opencg/mcp-server:local
```

The compose project is named `opencg`, so the network name `opencg_default` is stable.

### Claude Code

```bash
claude mcp add opencg -- \
  docker run -i --rm --network opencg_default \
  -e OPENCG__PIPELINE__URL=http://pipeline:8000 opencg/mcp-server:local
```

Append `--scope user` to make it available in every project. Check it with `claude mcp get opencg` (expect `✓ Connected`).

### Claude Desktop

Add this to `claude_desktop_config.json`, then restart Claude Desktop. The file is at `~/Library/Application Support/Claude/claude_desktop_config.json` on macOS and `%APPDATA%\Claude\claude_desktop_config.json` on Windows.

```json
{
  "mcpServers": {
    "opencg": {
      "command": "docker",
      "args": ["run", "-i", "--rm", "--network", "opencg_default",
               "-e", "OPENCG__PIPELINE__URL=http://pipeline:8000",
               "opencg/mcp-server:local"]
    }
  }
}
```

### Cursor

Add the same entry to `.cursor/mcp.json` (this project) or `~/.cursor/mcp.json` (all projects), then reload Cursor. Cursor uses the same `mcpServers` format.

## Connect by URL (Streamable HTTP)

The server also listens at `http://localhost:8181/mcp`, the same port as its health checks.

On a running stack, the admin UI's **Connect** page (`/connect`) gives the steps below for your deployment, with its address filled in, and one-click install buttons for claude.ai, VS Code and Cursor.

### Open mode (`OPENCG__AUTH__MODE=none`)

On a loopback-only stack `/mcp` is open:

```bash
claude mcp add --transport http opencg http://localhost:8181/mcp
```

To lock it down in `dev`, create an API key with `make api-key NAME=claude-code` and pass it as a header: `--header "Authorization: Bearer ock_…"`. API keys are refused unless `OPENCG__ENVIRONMENT=dev`.

### Signed-in mode (`OPENCG__AUTH__MODE=oidc`)

`/mcp` is an OAuth protected resource. It publishes `/.well-known/oauth-protected-resource`, which points clients at your identity provider, and clients sign in there. Point the client at the URL and follow its sign-in prompt:

```bash
claude mcp add --transport http opencg http://localhost:8181/mcp
```

In Claude Code, run `/mcp`, choose **opencg → Authenticate**, and sign in. Cursor uses the `url` form:

```json
{ "mcpServers": { "opencg": { "url": "http://localhost:8181/mcp" } } }
```

Claude Desktop reaches a server by URL through the `mcp-remote` bridge, which needs Node.js. A browser opens for you to sign in the first time it connects:

```json
{ "mcpServers": { "opencg": { "command": "npx", "args": ["mcp-remote", "http://localhost:8181/mcp"] } } }
```

With the bundled Keycloak in `dev` or `test`, clients on `localhost` register themselves, so that is all you need. Everywhere else they need a client ID: the bundled Keycloak refuses self-registration in `staging` and `production`, Entra ID has none, and other IdPs should restrict it. An administrator creates one client per kind of MCP client, as [`OPERATIONS.md`](./OPERATIONS.md#registering-mcp-clients-by-hand) describes, and gives you its client ID. A `403` from Keycloak's `/clients-registrations/` endpoint during sign-in means you need one.

Claude Code takes the client ID and a fixed callback port. The port must match the client's redirect URI, `http://localhost:<port>/callback`. If you already added `opencg` without a client ID, run `claude mcp remove opencg` first:

```bash
claude mcp add --transport http --client-id <client-id> --callback-port <port> opencg <mcp-url>
```

Cursor takes it in an `auth` object in `.cursor/mcp.json` (or `~/.cursor/mcp.json`). The client's redirect URI is `http://localhost:8787/callback`:

```json
{ "mcpServers": { "opencg": { "url": "<mcp-url>", "auth": { "CLIENT_ID": "<client-id>" } } } }
```

Claude Desktop's own connectors (Settings → Connectors) work like claude.ai; see the next section. A `claude_desktop_config.json` entry reaches a remote server through the `mcp-remote` bridge, which takes the callback port after the URL and the client ID as JSON. The client's redirect URI is then `http://localhost:<port>/oauth/callback`:

```json
{
  "mcpServers": {
    "opencg": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "<mcp-url>", "<port>", "--transport", "http-only",
        "--static-oauth-client-info", "{\"client_id\":\"<client-id>\"}"]
    }
  }
}
```

VS Code takes the client ID in an `oauth` object in `.vscode/mcp.json` (or your user profile's `mcp.json`, from the **MCP: Open User Configuration** command). The client's redirect URIs are `http://127.0.0.1:33418/` and `https://vscode.dev/redirect`:

```json
{ "servers": { "opencg": { "type": "http", "url": "<mcp-url>", "oauth": { "clientId": "<client-id>" } } } }
```

Without a client ID, VS Code uses the same entry without `oauth`, and asks you to sign in when it shows **Authentication required**.

In each, `<mcp-url>` is `${OPENCG__MCP__PUBLIC_URL}/mcp`, for example `https://opencg-mcp.example.com/mcp`.

### Install links

VS Code and Cursor open an install screen from a link, which the Connect page builds for you. Both carry only the server's name and address (and, for Cursor, a client ID), never a key:

- VS Code: `vscode:mcp/install?` followed by the URL-encoded `{"name":"opencg","type":"http","url":"<mcp-url>"}` (`vscode-insiders:` for Insiders).
- Cursor: `cursor://anysphere.cursor-deeplink/mcp/install?name=opencg&config=` followed by the base64url of `{"url":"<mcp-url>"}`.

## Connect from claude.ai

claude.ai's **Settings → Connectors → Add custom connector** needs an HTTPS URL it can reach, and `oidc` mode. claude.ai runs the sign-in from its own servers and returns to `https://claude.ai/api/mcp/auth_callback`, which is not a local address. So with the bundled Keycloak, claude.ai always needs a client an administrator created for it, in `dev` too. Claude Desktop's connectors are the same connectors and use the same client.

1. Expose the MCP port over HTTPS, for example through a tunnel, and set `OPENCG__MCP__PUBLIC_URL` to that base URL.
2. With the bundled Keycloak, expose it over HTTPS as well, because claude.ai fetches tokens from it. Set `OPENCG__KEYCLOAK__PUBLIC_URL` to its base URL and `OPENCG__AUTH__OIDC__ISSUER` to that URL plus `/realms/opencg`, then restart the stack with the two-file compose command in [Using the bundled Keycloak](./OPERATIONS.md#using-the-bundled-keycloak). Not with `make up-d`: once the issuer is a public URL, it no longer starts the bundled Keycloak.
3. Have an administrator create a confidential client for claude.ai, as in [Registering MCP clients by hand](./OPERATIONS.md#registering-mcp-clients-by-hand), and give you its client ID and secret. With your own IdP, register claude.ai there with the same redirect URI.
4. In claude.ai, add `https://<your-host>/mcp` as the connector. Under the OAuth client choice, pick **Your own OAuth client** (older dialogs: **Advanced settings**, **OAuth Client ID** and **OAuth Client Secret**), and enter the client ID and secret.

Success looks like claude.ai sending you to Keycloak's sign-in page, then listing openCG's tools under the connector.

The link `https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=openCG&connectorUrl=<url-encoded mcp-url>` opens step 4's dialog with the name and address filled in; the Connect page's **Add to Claude** button is that link.

## Connect from ChatGPT

ChatGPT, like claude.ai, connects from its own servers, so it needs the same HTTPS address, `oidc` mode, and with the bundled Keycloak a client an administrator created for it (steps 1 to 3 above, with ChatGPT's callback URL as the redirect URI). Custom MCP servers are available on ChatGPT's web app, and a Business or Enterprise workspace may need an admin's permission.

1. Open ChatGPT's plugins page, `https://chatgpt.com/plugins`, select **+**, then **Add custom MCP server**.
2. Enter a name, such as `openCG`, and `https://<your-host>/mcp` as the server URL.
3. Choose **OAuth**, and enter the client ID and secret from your administrator.
4. Tick the risk acknowledgement, select **Create as a plugin**, install it, and sign in.

ChatGPT has no install link, so the Connect page's ChatGPT button opens the plugins page, with the name and address beside it to copy.

Never expose a `none`-mode stack this way. The services refuse to start in `none` mode on a non-loopback bind address for that reason.

## Run the server on the host instead of Docker

To avoid a container per session, build the server once:

```bash
pnpm install && pnpm --filter @opencg/mcp-server build
```

Then use `node /absolute/path/to/opencg/services/mcp-server/dist/index.js` as the command, with the environment variables `OPENCG__PIPELINE__URL=http://localhost:8000` and `OPENCG__MCP__PORT=8199`. Any free port works for `OPENCG__MCP__PORT`; it is only the health endpoint.

## Identity

- **`none` mode:** every request runs as the stub identity: principal `local-dev`, roles `admin,reader`, tenant `default`. Override it with `OPENCG__IDENTITY__PRINCIPAL`, `OPENCG__IDENTITY__ROLES` and `OPENCG__TENANT`.
- **`oidc` mode:** identity comes only from the access token.

Either way, OPA decides what each identity may retrieve and do. See [`OPERATIONS.md`](./OPERATIONS.md#authentication-and-access-control).

## Troubleshooting

- **Connection error in the client.** Check the stack is up (`make ps`) and the MCP server is ready: `curl -s http://localhost:8181/readyz`.
- **`401` from `/mcp`.** The stack is in `oidc` mode: authenticate in the client, or use a dev API key.
- **Sign-in fails with `403` from `/clients-registrations/`.** The IdP refuses self-registration: give the client a client ID, as in [Signed-in mode](#signed-in-mode-opencg__auth__modeoidc).
- **Port 8181 is taken.** Set `OPENCG__MCP__HOST_PORT` in `.env`, restart, and use the new port in the client config.
