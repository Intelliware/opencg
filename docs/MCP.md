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
| `opencg/search` | Planned | Lightweight search returning entity IDs and scores |
| `opencg/get_entity` | Planned | Fetches one entity by ID |
| `opencg/submit_feedback` | Planned | Rates a past retrieval as useful or not |

Planned tools are advertised but return `not_implemented_in_mvp`.

### What `retrieve_for_context` returns

The model reads only the fragments and the `correlation_id`. Token usage, latency and cost per stage go in the result's `_meta` field, under `opencg/usage`, with the context hash under `opencg/final_context_hash`. MCP clients don't pass `_meta` to the model, so telemetry costs no tokens. The same figures are in the audit record and the metrics.

The optional `filters` argument narrows the search. It takes two keys, each one value or a list:

- `source`: the connector, for example `git`;
- `classification`: for example `public` or `["public", "internal"]`.

Any other key is rejected with `invalid_arguments`. A filter can't widen access: the caller still sees only what their roles allow.

```json
{ "query": "What is the NSF fee?", "filters": { "classification": "public" } }
```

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

In Claude Code, run `/mcp`, choose **opencg → Authenticate**, and sign in. Cursor and Claude Desktop use the `url` form:

```json
{ "mcpServers": { "opencg": { "url": "http://localhost:8181/mcp" } } }
```

With the bundled Keycloak, clients on `localhost` register themselves automatically. Entra ID has no dynamic registration, so pre-register a client and enter its ID; see [`OPERATIONS.md`](./OPERATIONS.md#connecting-your-own-idp-entra-id-okta-auth0-keycloak).

## Connect from claude.ai

claude.ai's **Settings → Connectors → Add custom connector** needs an HTTPS URL it can reach, and `oidc` mode.

1. Expose the MCP port, for example through a tunnel.
2. Set `OPENCG__MCP__PUBLIC_URL` to that base URL and restart the stack.
3. Add `https://<your-host>/mcp` as the connector. claude.ai discovers your IdP from the protected-resource metadata and runs the sign-in.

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
- **Port 8181 is taken.** Set `OPENCG__MCP__HOST_PORT` in `.env`, restart, and use the new port in the client config.
