# Design: add-contributor-guides

## Context

`add-foundation` planned four documents (tasks 16.2–16.4, 16.6): an architecture narrative mapped to a reference architecture image, a connector guide, a model-provider guide, and the image itself under `docs/reference-architecture/`. Since then `docs/ARCHITECTURE.md` was written without the reference architecture, the image was never committed, and the connector and provider interfaces were left for two Next items, `add-connector-framework` (#46) and `add-provider-adapters` (#45). Both are implemented on draft branches and both hand the how-to guides to this item.

## Goals

- A contributor can add a connector or a provider adapter from the guide, the linked worked example and the contract tests, without reading the framework's internals first.
- The guides cannot silently drift from the code.
- `docs/ARCHITECTURE.md` shows the reference architecture and where openCG stands against each layer.

## Non-goals

- Changing either interface. If writing a guide shows that an interface is awkward, that is a new roadmap item, not an edit here.
- Operator configuration. Configuring sources, schedules, secrets and providers stays in `docs/OPERATIONS.md`, as #45 and #46 write it.

## Decisions

### D1. Build after #45 and #46 merge

The guides describe `Connector`, `CONNECTORS`, `check_connector_contract`, `EmbeddingProvider`, `ChatProvider`, `CLIENTS` and `ADAPTER_CAPABILITIES`, none of which exist on `main` yet. The roadmap item's `Depends on` becomes `add-connector-framework, add-provider-adapters`. The reference-architecture section (phase 1) depends on neither and can be built first.

*Alternative:* write the guides now against the branches. Rejected: the branches are drafts, review may rename things, and a guide that names a missing class fails its own drift test.

### D2. Add the reference architecture to the existing `ARCHITECTURE.md`, as Mermaid

The page already has the narrative the item asked for. What is missing is the layered picture and the mapping. A new section, "The reference architecture", goes after the opening paragraph and before "The retrieval pipeline": one Mermaid diagram of the layers, then a table with one row per layer: the layer, what it is for, the openCG component, and its state (built, or planned with a link to `ROADMAP.md`). The existing sections are not rewritten.

The original image is not in the repository. Rather than block on it, the diagram is redrawn from `add-foundation`'s design and the current stack. `openspec/project.md` is pointed at this section, and the missing `docs/reference-architecture/` folder is not created.

*Alternatives:* commit a PNG (not diffable, against STYLE rule 8, and we don't have it); write a separate `docs/REFERENCE_ARCHITECTURE.md` (splits one topic across two pages, against "one home per fact").

### D3. The guides live in `docs/`, for integrators

`docs/STYLE.md` gives `docs/` to "operators and integrators" and `CONTRIBUTING.md` to the contribution process. Writing a connector or adapter is integration work that a team may do in a fork without contributing it back, so the guides go in `docs/`. `CONTRIBUTING.md` links to them, and the STYLE table's `docs/*.md` row adds "extension guides" to what it holds.

### D4. Explain, then point at the code; don't copy it

Each guide follows STYLE: a first paragraph naming the reader and outcome, the model before the reference, numbered steps with a success check. It shows a short skeleton of a new class (methods and signatures only), and links to the worked example (`connectors/git.py`, `openai_compatible.py`) and the contract test instead of reproducing them. The rules section is a short table: rule, why, and what enforces it (a startup check, the contract test, a metric, review).

### D5. Drift tests, one per guide, in the service that owns the interface

- `services/ingestion/tests/test_connector_guide.py` reads `docs/CONNECTORS.md` and asserts it names, in backticks, every public method and classmethod defined on `Connector`, abstract or not (today `uri_prefix_for`, `validate_source`, `sensitive_strings`, `discover`, `list_changes`, `fetch`, `chunk`, `metadata`), except the lifecycle helper `close`, plus `CONNECTORS` and `check_connector_contract`. Reading only `__abstractmethods__` would miss the methods with defaults.
- `services/pipeline/tests/test_model_providers_guide.py` reads `docs/MODEL_PROVIDERS.md` and asserts it names every method of `EmbeddingProvider`, `ChatProvider` and `Reranker`, `CLIENTS`, `ADAPTER_CAPABILITIES`, and every adapter key in `ADAPTER_CAPABILITIES`.

The method lists are read from the classes at test time, so adding a method without documenting it fails the test. The tests find the repository root from `__file__`, as existing pipeline tests that read repository files do.

*Alternative:* execute a code block from the guide as a test. Rejected for now: it couples prose to a runnable example and makes the guide harder to edit; the contract test already proves the worked example.

### D6. The provider guide covers adapters, not new capabilities

Adding an adapter for an existing capability (embeddings, chat, rerank) is mechanical once the registry exists. Adding a new capability touches config, call sites, metrics and the spec, so the guide says it needs an OpenSpec change and a roadmap item, and stops there. The connector guide likewise says that a new connector is an OpenSpec change with a roadmap item, and links to `CONTRIBUTING.md`.

### D7. A new `documentation` capability

The roadmap item names `new: documentation`. Its requirements are about specific documents and their tests; folding them into `release-readiness` would mix "the project is releasable" with "these guides exist and stay accurate". The capability starts small and can absorb later documentation requirements.

## Risks

- **#45 or #46 changes shape in review.** Mitigation: D1 waits for both to merge, and D5's tests catch later drift.
- **The redrawn reference architecture differs from the original image.** Mitigation: it is drawn from `add-foundation`'s design, which records where openCG diverged; the owner can supply the original (open question 1).
- **Docs go stale on the "planned" rows.** Mitigation: the row names the roadmap item; the change that ships it updates the row, and reviewers check it as part of "Documentation matches the running system".

## Migration plan

None. Documentation and tests only; nothing to deploy or roll back.

## Open questions

1. **The original reference architecture image.** Does the owner still have it, and should it be committed beside the Mermaid version for provenance? Default: Mermaid only, no image, and `openspec/project.md` stops pointing at the missing folder.
2. **Does the reference architecture keep layers openCG has chosen not to build** (for example a separate cache layer: Valkey runs and holds admin UI sessions, but its cache and streams roles are not built)? Default: show every layer of the original design, mark each one built, planned or not planned, and say why in one line.
3. **A guide for adding an MCP tool or a pipeline stage.** Not in this item's Scope. Default: no; add a roadmap item if contributors ask.
