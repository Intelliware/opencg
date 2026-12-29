# documentation Specification

## Purpose
Give contributors the architecture narrative and how-to guides they need to extend openCG: the reference architecture in the architecture page, a guide to adding a connector and a guide to adding a model provider, each kept in step with the interface it describes.

## Requirements

### Requirement: Reference architecture in the architecture page

`docs/ARCHITECTURE.md` SHALL have a section titled "The reference architecture", before "The retrieval pipeline", with a Mermaid diagram of the reference architecture's layers and a table that maps each layer to the openCG component implementing it, or marks it planned with a link to `ROADMAP.md`, or not planned with a one-line reason.

#### Scenario: Every layer is mapped

- **WHEN** a reader opens `docs/ARCHITECTURE.md`
- **THEN** a Mermaid block appears under "The reference architecture"
- **AND** every layer in the diagram has exactly one row in the table with a state of built, planned or not planned

#### Scenario: A planned layer links to its roadmap item

- **WHEN** a row's state is planned
- **THEN** the row links to `ROADMAP.md`

### Requirement: No dangling reference-architecture pointer

`openspec/project.md` SHALL point at the reference architecture section of `docs/ARCHITECTURE.md`, and no user-facing document (`README.md`, `CONTRIBUTING.md`, `docs/`, `openspec/project.md`) MAY refer to `docs/reference-architecture/` unless that folder exists.

#### Scenario: The project context points at a real section

- **WHEN** a contributor follows the reference architecture link in `openspec/project.md`
- **THEN** it resolves to the "The reference architecture" heading in `docs/ARCHITECTURE.md`

#### Scenario: No user-facing document points at the missing folder

- **WHEN** a reader searches `README.md`, `CONTRIBUTING.md`, `docs/` and `openspec/project.md` for `docs/reference-architecture/`
- **THEN** there is no match, unless that folder exists

### Requirement: Connector guide

`docs/CONNECTORS.md` SHALL explain how to write a connector: the sync model, the `Connector` methods and class hooks, registering in `CONNECTORS`, and testing with `check_connector_contract`. It SHALL link to the git connector as the worked example and to `docs/OPERATIONS.md` for configuring sources, and SHALL NOT repeat the configuration reference.

#### Scenario: A reader can find each step

- **WHEN** a reader opens `docs/CONNECTORS.md`
- **THEN** it opens with an H1 and a paragraph naming who it is for
- **AND** it has numbered steps to implement, register and test a connector, ending with what a passing contract test looks like

### Requirement: Connector rules are stated

`docs/CONNECTORS.md` SHALL state the rules every connector keeps, each with what enforces it: unmapped classification keys are skipped, not ingested at a weaker label; deletions stay under the source's URI prefix; secrets are references and never stored or logged; blocking work runs off the event loop; chunking uses an existing chunker.

#### Scenario: The classification rule is explained

- **WHEN** a reader looks up how a connector sets classification
- **THEN** the guide says a document whose key is not in the source's classification map is skipped and counted
- **AND** it names what enforces the rule

### Requirement: Connector guide stays in step with the interface

An ingestion unit test SHALL fail when `docs/CONNECTORS.md` does not name, in backticks, every public method and classmethod defined on `Connector` (abstract or with a default, such as `list_changes`, `chunk`, `metadata` and `validate_source`) except the lifecycle helper `close`, plus `CONNECTORS` and `check_connector_contract`. The method list MUST be read from the class at test time.

#### Scenario: A new abstract method is undocumented

- **WHEN** a contributor adds an abstract method to `Connector` and does not mention it in `docs/CONNECTORS.md`
- **THEN** the ingestion test suite fails, naming the missing method

#### Scenario: An overridable default method is renamed

- **WHEN** a contributor renames `chunk` on `Connector` and the guide still names the old method
- **THEN** the ingestion test suite fails, naming the new method

### Requirement: Model provider guide

`docs/MODEL_PROVIDERS.md` SHALL explain how to add a provider adapter for an existing capability: capabilities, adapters and the registry; the protocol to implement; registering in `CLIENTS` and `ADAPTER_CAPABILITIES`; and testing with recorded responses. It SHALL link to the OpenAI-compatible adapter as the worked example and to `docs/OPERATIONS.md` for choosing providers.

#### Scenario: A reader can find each step

- **WHEN** a reader opens `docs/MODEL_PROVIDERS.md`
- **THEN** it opens with an H1 and a paragraph naming who it is for
- **AND** it has numbered steps to implement, register and test an adapter, ending with how to select it in `opencg.yaml`

#### Scenario: New capabilities are out of the guide's reach

- **WHEN** a reader wants a model capability openCG does not call today
- **THEN** the guide says that needs an OpenSpec change and a roadmap item, and links to `CONTRIBUTING.md`

### Requirement: Provider adapter rules are stated

`docs/MODEL_PROVIDERS.md` SHALL state the rules every adapter keeps, each with what enforces it: report tokens from the response's usage (or the existing estimate), emit the `model.embed`, `model.chat` or `model.rerank` span, count errors in `opencg_provider_errors_total`, raise `ProviderResponseError` on a malformed response, send the key only to its own `base_url` and never log it.

#### Scenario: Tests never reach a paid provider

- **WHEN** a reader looks up how to test an adapter
- **THEN** the guide says to replay recorded responses through a mocked HTTP transport
- **AND** it says no test, check or default may call a paid provider

### Requirement: Provider guide stays in step with the registry

A pipeline unit test SHALL fail when `docs/MODEL_PROVIDERS.md` does not name, in backticks, every method of `EmbeddingProvider`, `ChatProvider` and `Reranker`, `CLIENTS`, `ADAPTER_CAPABILITIES`, or every adapter key in `ADAPTER_CAPABILITIES`. The lists MUST be read from the code at test time.

#### Scenario: A new adapter is undocumented

- **WHEN** a contributor registers a new adapter and does not list it in `docs/MODEL_PROVIDERS.md`
- **THEN** the pipeline test suite fails, naming the missing adapter

### Requirement: Guides are discoverable

The README's Documentation table SHALL link to `docs/CONNECTORS.md` and `docs/MODEL_PROVIDERS.md` (one shared row, since the README's tables are capped at 12 rows), `CONTRIBUTING.md` SHALL link to both, and the docs list in `AGENTS.md` and its three mirrors SHALL name both. `make check-docs` and `make check-agent-guides` MUST pass.

#### Scenario: The checks pass with the new guides

- **WHEN** CI's `static` job runs with both guides added
- **THEN** `make check-docs` reports no problem for either guide or the README
- **AND** `make check-agent-guides` passes
