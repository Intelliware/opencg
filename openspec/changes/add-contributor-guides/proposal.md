# add-contributor-guides

Roadmap item: [`add-contributor-guides`](../../../ROADMAP.md#add-contributor-guides)

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-contributor-guides` (Next band; from `add-foundation` tasks 16.2–16.4 and 16.6). The item's Problem: there is no architecture narrative tied to the reference architecture, and no guide for adding a connector or a model provider.

Two things have changed since the item was written:

- **`docs/ARCHITECTURE.md` already exists.** It explains the pipeline stages, the services and stores, ingestion, the data model and the business rules. What it lacks is the *reference architecture*: the layered picture of enterprise context engineering that the project was designed against. `openspec/project.md` points at `docs/reference-architecture/` for it, but that folder was never created, so the pointer is dead.
- **The two interfaces the guides describe are now being built.** Draft PR #46 (`add-connector-framework`) defines the `Connector` interface, its registry and `check_connector_contract`. Draft PR #45 (`add-provider-adapters`) defines `EmbeddingProvider` and `ChatProvider` beside `Reranker`, the adapter registry and the OpenAI-compatible adapter. Both proposals say this item owns the how-to guides (`docs/CONNECTORS.md` and `docs/MODEL_PROVIDERS.md`) and document only operator settings themselves.

Four connector items (`add-custom-api-connector`, `add-web-indexer`, `add-sharepoint-connector`, `add-confluence-connector`) and `add-anthropic-adapter` will each be written against these interfaces. A guide written once saves each of them rediscovering the rules (classification fails closed, deletions stay under the source's URI prefix, secrets are references, every model call is token-accounted, tests never reach a paid provider).

This item is outside Now and is not a benchmark row: it changes documentation and adds two small tests, and no retrieval behaviour. It is proposed now under the owner's instruction (2026-12-08) to execute the whole roadmap.

## What Changes

- **The reference architecture in `docs/ARCHITECTURE.md`.** A new section near the top, before the stage table, with a Mermaid diagram of the reference architecture's layers (sources and ingestion; catalogue, vectors and graph; identity; retrieval, entitlement, assembly; audit; model providers; observability; the MCP surface). A table maps each layer to the openCG component that implements it, or marks it as planned and links to `ROADMAP.md`. No image file; the diagram is Mermaid so it can be reviewed and diffed (STYLE rule 8).
- **`docs/CONNECTORS.md`: how to write a connector.** For someone adding a source type. It explains the sync model first (discover, list changes since a cursor, fetch, chunk, metadata), then the five methods, the class-level hooks (`validate_source`, `uri_prefix_for`, `sensitive_strings`), registering in `CONNECTORS`, the rules every connector must keep (classification and unmapped keys, the URI prefix, deletions, secrets, off-event-loop work, the two existing chunkers), and testing with `check_connector_contract` and `FixtureConnector`. It links to `GitConnector` as the worked example and to `docs/OPERATIONS.md` for configuring sources, rather than repeating either.
- **`docs/MODEL_PROVIDERS.md`: how to add a model provider adapter.** For someone connecting openCG to another model server. It explains capabilities, adapters and the registry first, then the protocol to implement, registering in `CLIENTS` and `ADAPTER_CAPABILITIES`, the rules every adapter must keep (usage from the response, the `model.embed` / `model.chat` / `model.rerank` spans, `opencg_provider_errors_total`, strict response checks raising `ProviderResponseError`, the key sent only to its own `base_url` and never logged), and testing with recorded responses through a mocked transport. It links to the OpenAI-compatible adapter as the worked example and to `docs/OPERATIONS.md` for choosing providers.
- **Two drift tests.** An ingestion test fails when `docs/CONNECTORS.md` stops naming one of `Connector`'s methods or hooks; a pipeline test fails when `docs/MODEL_PROVIDERS.md` stops naming a protocol method or a registered adapter. They keep the guides honest as the interfaces change.
- **Discoverability.** One shared row for both guides in the README's Documentation table; links from `CONTRIBUTING.md`; the `docs/*.md` row in `docs/STYLE.md` mentions extension guides; the docs list in `AGENTS.md` and its three mirrors names them; `openspec/project.md` points at the new architecture section instead of the missing folder; a CHANGELOG entry.

Out of scope: any change to the connector or provider interfaces themselves (the guides describe them as built); a guide for adding a new model *capability* (that needs an OpenSpec change of its own, and the guide says so); a guide for adding an MCP tool or a pipeline stage; operator configuration, which stays in `docs/OPERATIONS.md`.

## Capabilities

### New Capabilities

- `documentation`: the reference architecture in `docs/ARCHITECTURE.md`, the connector and model-provider guides, their drift tests, and how they are linked.

### Modified Capabilities

None. `release-readiness` "Documentation matches the running system" is unchanged; the new requirements sit beside it.

## Impact

- **Docs:** `docs/ARCHITECTURE.md` (new section), new `docs/CONNECTORS.md` and `docs/MODEL_PROVIDERS.md`, `README.md` (one table row), `CONTRIBUTING.md`, `docs/STYLE.md` (one table cell), `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md` (the docs line under "Where stuff lives"), `openspec/project.md`, `CHANGELOG.md`.
- **Tests:** `services/ingestion/tests/test_connector_guide.py` and `services/pipeline/tests/test_model_providers_guide.py`. No production code changes.
- **Behaviour, data, API, security:** none.
- **Roadmap:** the item's `Depends on` changes from `none` to `add-connector-framework, add-provider-adapters`: the guides describe interfaces that exist only on those branches, so this change is built after both merge (design D1). Its Scope is restated to say that `docs/ARCHITECTURE.md` gains the reference architecture rather than being written from scratch.
- **In-flight overlap:**
  - #46 edits `docs/ARCHITECTURE.md` (ingestion flow, new table) and #45 edits its Stack rows and `docs/OPERATIONS.md`. This change adds a separate section and leaves those passages alone.
  - #39 (`add-rerank-and-compression`) and the intent-classifier item add planned stages; the reference architecture table marks them planned until they ship, and whichever change ships them updates the row.
  - #55, #56 (custom API and web connectors) are written against #46's interface; once this change lands, their authors can follow the guide, and nothing in them needs to change.
