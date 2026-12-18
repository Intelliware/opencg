<p align="center">
  <img src="./docs/assets/opencg-logo.png" alt="Open Context Graph logo" width="120" height="120" />
</p>

<h1 align="center">Open Context Graph</h1>

<p align="center">
  <em>Your organisation's knowledge, served to any AI tool, with access control and an audit trail.</em>
</p>

<p align="center">
  <a href="https://github.com/Intelliware/opencg/actions/workflows/ci.yml"><img src="https://github.com/Intelliware/opencg/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT licence" /></a>
</p>

---

AI tools answer better when they can see your organisation's own documents, code and decisions. Giving every tool its own copy, or pointing it at a raw vector database, loses track of who may see what and leaves no record of what was used. Open Context Graph (openCG) is an open-source, self-hosted context layer that fixes this. It ingests your sources into one private catalogue and knowledge graph, and serves them to Claude, Cursor or any agent through a single [MCP](https://modelcontextprotocol.io) endpoint. It checks each person's access on every request and records every answer.

It lets you:

- **Ingest** git repositories into a catalogue: code is split by symbol, text by paragraph, and both are embedded locally.
- **Retrieve** the most relevant context for a question, using meaning and keywords together, within a token budget.
- **Govern** what each person sees: every fragment is classified, and a policy decides per request, so two people asking the same question can get different answers.
- **Connect** Claude Code, Claude Desktop, Cursor, claude.ai or your own agents over MCP.
- **Inspect** queries, vectors, entities and the knowledge graph in an admin UI, browse the domain's vocabulary by kind, and confirm or reject extracted relationships.
- **Observe** every request: an immutable audit row, an OpenTelemetry trace, and its token usage and estimated cost.

openCG helps most when:

- several AI tools or agents need the same organisational knowledge;
- some of that knowledge is confidential to a team or role;
- you need to show afterwards what an AI was given, and why;
- the content must stay on infrastructure you control.

With one small corpus and one user, a plain vector store may be enough.

## Quickstart

This runs openCG on your machine with Docker Compose, ingests a public repository, and asks it a question. You need:

- Docker with Compose v2, `make`, `git`, `curl` and `jq`;
- about 8 GB of free memory, and 3–5 minutes for the first start;
- optionally, an [Ollama Cloud](https://ollama.com) API key in `OPENCG__PROVIDERS__CHAT__API_KEY`, for knowledge-graph extraction. Without it, everything else works.

1. Clone the repository and create `.env`:

   ```bash
   git clone https://github.com/Intelliware/opencg.git && cd opencg
   cp .env.example .env
   ```

   The defaults run a single-user stack bound to `127.0.0.1`, with no sign-in.

2. Build and start the stack. The first start pulls the images and the embedding model:

   ```bash
   make up-d
   ```

   When the command returns, run `make ps` and wait until every service shows `(healthy)`.

3. Ingest a public repository:

   ```bash
   make ingest-git REPO=https://github.com/anthropics/anthropic-cookbook
   ```

   When it finishes, it prints a summary such as `Ingested <files> files / <chunks> chunks from https://github.com/anthropics/anthropic-cookbook truncated=none tombstoned=0`.

4. Ask the pipeline a question directly:

   ```bash
   curl -sS -X POST http://localhost:8000/retrieve \
     -H 'content-type: application/json' \
     -d '{"correlation_id": "hello-001", "tool": "retrieve_for_context",
          "identity": {"principal": "local-dev", "roles": ["reader"], "tenant": "default"},
          "query": "how do I use prompt caching?", "token_budget": 2000}' | jq
   ```

   You get the best-matching fragments, each with its source and classification. You also get a per-stage record of the tokens, latency and cost spent (abridged):

   ```json
   {
     "correlation_id": "hello-001",
     "fragments": [
       {
         "source_uri": "git://anthropic-cookbook/<path>",
         "title": "<file name>",
         "text": "<the matching chunk>",
         "classification": "internal",
         "score": 0.0164,
         "tokens": 241
       }
     ],
     "usage": {
       "by_stage": [
         { "stage": "identity", "latency_ms": 0 },
         { "stage": "hybrid_retrieval", "model": "nomic-embed-text", "tokens_in": 8, "latency_ms": 310 },
         { "stage": "entitle", "latency_ms": 1 },
         { "stage": "assemble", "latency_ms": 0 }
       ],
       "estimated_cost_usd": 0.0
     }
   }
   ```

5. Connect Claude Code and ask the same thing in your own words:

   ```bash
   claude mcp add opencg -- \
     docker run -i --rm --network opencg_default \
     -e OPENCG__PIPELINE__URL=http://pipeline:8000 opencg/mcp-server:local
   ```

   Run `claude mcp get opencg` and expect `✓ Connected`. Then ask: *"Use opencg to find what the cookbook says about prompt caching."* Claude calls `opencg/retrieve_for_context` and answers from the fragments it gets back.

6. Open the admin UI at <http://localhost:3000>. **Queries** shows the requests you just made, with their fragments, tokens and latency. **Graph** shows the code relationships found in the repository.

To see access control in action, with personas who get different answers to the same question, [try the demo](#try-the-demo). Every port can be moved in `.env` if it collides with something; see [`docs/OPERATIONS.md`](./docs/OPERATIONS.md#network-exposure-and-host-ports).

## How it works

Every request from an AI tool runs the same stages. Each one answers a single question:

| Stage | Question it answers | What openCG does |
|---|---|---|
| Identity | Who is asking? | Reads the caller's access token, or uses the local stub identity |
| Hybrid retrieval | What is relevant? | Searches by meaning (Qdrant) and by keyword (Postgres full-text), then fuses the two rankings |
| Supersession | Which version is current? | Leaves out document versions that a newer one replaces, unless the caller asks for history |
| Entitle | What may they see? | Asks OPA about each candidate's classification against the caller's roles, and drops what is denied |
| Rerank (optional) | Which passages answer best? | A local cross-encoder reads the question with each allowed passage and puts the best answers first |
| Compress (optional) | How to fit more? | Drops repeats, then whole passages that don't fit, before cutting any text |
| Assemble | What fits? | Keeps the best allowed fragments that fit the token budget |
| Audit | What happened? | Writes one append-only row with every decision, the policy revision, tokens and cost |

Ingestion feeds the catalogue. It clones a repository, splits code by symbol and text by paragraph, embeds each chunk with a local Ollama model, and stores it in Postgres and Qdrant. Each run stamps a classification on what it ingests: `public`, `internal` or `confidential:<domain>`. Code relationships go straight into the knowledge graph. Relationships a chat model finds in text wait as candidates until someone confirms them in the admin UI. The model also sorts concepts into kinds, such as "Payment rail", and openCG records which document every graph fact came from.

```mermaid
flowchart LR
  ai["AI tools: Claude, Cursor, agents"] --> mcp["MCP server :8181"]
  browser["Browser"] --> ui["Admin UI :3000"]
  mcp --> pipe["Pipeline :8000"]
  ui --> pipe
  pipe --> opa["OPA: policy"]
  pipe --> stores[("Postgres + AGE, Qdrant")]
  pipe --> ing["Ingestion :8100"]
  ing --> stores
  ing --> src[("Git repositories")]
  pipe -.-> idp["OIDC issuer"]
  mcp -.-> idp
```

| Component | Technology | Role | Port |
|---|---|---|---|
| MCP server | TypeScript, MCP SDK | Serves the tools to AI clients over stdio or HTTP | 8181 |
| Pipeline | Python, FastAPI | Retrieval, admin and graph APIs | 8000 |
| Ingestion | Python, FastAPI, CLI | Clones, chunks, embeds and extracts | 8100 |
| Admin UI | Next.js | Inspection and graph review | 3000 |
| Postgres + Apache AGE | PostgreSQL 16 | Catalogue, knowledge graph, audit logs | 5432 |
| Qdrant | Qdrant | Vectors | 6333 |
| Ollama | Ollama | Local embeddings | 11435 |
| OPA | Open Policy Agent | Entitlement and action decisions | 8281 (debugging) |

**Sign-in.** In the default `none` mode every request runs as a local stub identity, and the services refuse to start unless they are bound to loopback. For anything shared, set `OPENCG__AUTH__MODE=oidc`. Every service then requires an access token from your identity provider (Entra ID, Okta, Auth0, or the bundled Keycloak). OPA applies the same policy in both modes.

The full design, the data model and the business rules are in [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md).

## Use it from your AI tools

The MCP server exposes these tools:

| Job | Tool |
|---|---|
| Find context for a question | `opencg/retrieve_for_context` |
| Walk the knowledge graph from a concept | `opencg/traverse_graph` |
| Find a concept's ID, or follow the links a document declares | `opencg/lookup_graph` |
| Rate a retrieval you were given | `opencg/submit_feedback` |
| Planned: search by ID, fetch an entity | `opencg/search`, `opencg/get_entity` (they return `not_implemented_in_mvp`) |

**Claude Code** (stdio, using the running stack's image):

```bash
claude mcp add opencg -- \
  docker run -i --rm --network opencg_default \
  -e OPENCG__PIPELINE__URL=http://pipeline:8000 opencg/mcp-server:local
```

**Claude Desktop** (`claude_desktop_config.json`) and **Cursor** (`.cursor/mcp.json` or `~/.cursor/mcp.json`) use the same entry:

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

Restart the client after editing its config. Any client can also connect by URL at `http://localhost:8181/mcp`, and in `oidc` mode it signs in through your identity provider. Connecting by URL, signed-in mode, claude.ai connectors and troubleshooting are covered in [`docs/MCP.md`](./docs/MCP.md).

## Try the demo

Three synthetic content packs (wealth, payments and retail banking, at the fictional Juniper Bay Financial Group) show the same question getting different answers per role. They also show the knowledge graph and the cost of each request:

```bash
make demo-up && make demo-seed     # signed-in stack, demo personas, all three packs
```

Then connect Claude Code, Claude Desktop or Cursor and follow the scripts in [`docs/DEMO.md`](./docs/DEMO.md).

## Admin UI

| Page | What it shows |
|---|---|
| `/` | Overview: recent queries, entity and candidate-edge counts, connectors, top sources |
| `/queries` | Recent retrievals with audit detail: tokens, fragments, principal, latency |
| `/vectors` | Search the catalogue by meaning, with score, source and snippet |
| `/entities` | Browse, filter and sort entities, with each document's quality score; open one for its description, its model-written understanding (which you can rate), its lineage, or to tombstone it |
| `/ingestion` | Connectors and their configured sources, recent runs, and a "Run now" form for git ingests |
| `/graph` | An interactive map of the knowledge graph, plus concept search, candidate review and the relationship vocabulary |
| `/ontology` | The domain's vocabulary: browse concepts by kind, review the kinds the model proposed, and open a concept to edit its kind, definition and links and to see where it came from |
| `/chat` | Test: ask a question and see how the answer was built: the model's tool calls, the context it read, why each source was chosen, the graph behind it and the source of each citation |
| `/agent` | Test: simulate an orchestrator agent. Give it a goal and see how it finds context in openCG and plans work for other agents; lookups are real, actions are simulated |
| `/help` | Whether the services are answering, how to connect an AI tool, and every keyboard shortcut |

Press `⌘K` (or `Ctrl+K`) to jump to any page or action, and `?` to see every keyboard shortcut; [`docs/ADMIN_UI.md`](./docs/ADMIN_UI.md) covers the palette, shortcuts, themes and sign-in modes.

When an action fails, the admin UI tells you why and leaves the page as it was. Deleting, tombstoning or deprecating something asks you to confirm first.

## Status and roadmap

openCG is early. Version 0.1.0 was its first public release, and `main` has moved on since; the [`CHANGELOG.md`](./CHANGELOG.md) lists what has been added since then. On `main`, openCG works end to end on Docker Compose:

- git ingestion with code and text knowledge-graph extraction, run once or kept in sync on a schedule;
- a short description and a rated, model-written understanding of every document, with a quality score from the ratings;
- hybrid retrieval with per-request entitlement and an immutable audit log;
- knowledge-graph reads and edits under the same entitlement, so each person sees only concepts and edges backed by documents they may read (since 2026-12-10). This adds a database script, `085_concept_source.sql`, with two tables that record what each document said about each concept and when each document was last extracted. A stack created before then needs that script and a re-extraction; see [upgrading a stack that already has a graph](./docs/OPERATIONS.md#upgrading-a-stack-that-already-has-a-graph);
- a domain ontology on the knowledge graph (since 2026-12-10): concepts sorted into kinds a chat model proposes and you review, links from concepts to the documents and code behind them, `implemented_by` edges from concepts to matching code symbols, and lineage for every graph fact, all under the same entitlement. This adds a database script, `100_ontology.sql`, with tables for kinds and their labels, links, and an append-only lineage log. A stack created before then needs that script; see [concept kinds, links and lineage](./docs/OPERATIONS.md#concept-kinds-links-and-lineage);
- import of Apache Ossie semantic models (since 2026-12-11): datasets, fields, metrics and relationships become confirmed concepts and edges, visible only to people who may read the model's classification. This adds a database script, `120_ossie_import.sql`; see [importing an Apache Ossie semantic model](./docs/OPERATIONS.md#importing-an-apache-ossie-semantic-model);
- several tenants in one deployment, each seeing only its own catalogue, vectors and graph ([`docs/OPERATIONS.md`](./docs/OPERATIONS.md#tenants));
- OIDC sign-in with any provider, and OPA policy;
- the admin UI, structured JSON logs from every service, and optional Prometheus, Alertmanager, Tempo, Loki and Grafana for metrics, alert rules, traces and searchable logs (`make up-obs`; the [runbook](./docs/OPERATIONS.md#observability) has the Grafana address and the extra RAM).

Reranking and compression are built and off by default while the benchmark measures them ([`docs/OPERATIONS.md`](./docs/OPERATIONS.md#reranking-and-compression)). Not built yet: connectors beyond git and JSON APIs, intent classification, background enrichment and a production deployment profile. [`ROADMAP.md`](./ROADMAP.md) has the prioritised backlog. Current limitations are listed under [known issues](./docs/OPERATIONS.md#known-issues).

## Documentation

| Topic | Document |
|---|---|
| Design, components, data model and business rules | [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) |
| Connecting AI tools over MCP | [`docs/MCP.md`](./docs/MCP.md) |
| Using the admin UI: pages, command palette, keyboard shortcuts, themes and sign-in modes | [`docs/ADMIN_UI.md`](./docs/ADMIN_UI.md) |
| Every HTTP endpoint | [`docs/API.md`](./docs/API.md) |
| Running the stack: ports, sign-in, policy, ingestion, observability, troubleshooting | [`docs/OPERATIONS.md`](./docs/OPERATIONS.md) |
| The banking demo and its scripts | [`docs/DEMO.md`](./docs/DEMO.md) |
| Installing openCG on Kubernetes with the Helm chart | [`docs/KUBERNETES.md`](./docs/KUBERNETES.md) |
| Extending openCG: writing a connector or a model provider adapter | [`docs/CONNECTORS.md`](./docs/CONNECTORS.md), [`docs/MODEL_PROVIDERS.md`](./docs/MODEL_PROVIDERS.md) |
| The benchmark: arms, scoring, running it and reading the scorecard | [`docs/BENCHMARK.md`](./docs/BENCHMARK.md) |
| The knowledge-graph extraction prompt | [`docs/EXTRACTOR_PROMPT.md`](./docs/EXTRACTOR_PROMPT.md) |
| Contributing (setup, tests, pull requests, documentation style) and reporting vulnerabilities | [`CONTRIBUTING.md`](./CONTRIBUTING.md), [`docs/STYLE.md`](./docs/STYLE.md), [`SECURITY.md`](./SECURITY.md) |
| Specifications for every capability | [`openspec/specs/`](./openspec/specs/) |

## Contributing

Contributions are welcome. Every feature starts as an [OpenSpec](https://github.com/Fission-AI/OpenSpec) proposal that is agreed before code is written. [`CONTRIBUTING.md`](./CONTRIBUTING.md) covers setup, the workflow, the test tiers and what a pull request needs, and [`ROADMAP.md`](./ROADMAP.md) lists work ready to pick up.

## License

[MIT](./LICENSE), copyright Electric Mind. Third-party components and their licences are listed in [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md). Code ingestion uses [graphifyy](https://github.com/safishamsi/graphify) (MIT) to find the symbols in source code. Report vulnerabilities as described in [`SECURITY.md`](./SECURITY.md).
