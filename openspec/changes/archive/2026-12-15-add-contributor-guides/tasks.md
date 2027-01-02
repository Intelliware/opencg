## 0. Before building

- [x] 0.1 Owner approves this proposal; set the roadmap item to `in-progress` (Done: the owner merged the change in #74, and its roadmap item was already `in-progress`.)
- [x] 0.2 Phase 1 may start at once. Phases 2–4 wait until `add-connector-framework` (#46) and `add-provider-adapters` (#45) are merged to `main`; rebase on `main` first and re-read the merged `connectors/base.py`, `connectors/registry.py`, `connectors/testing.py`, `providers.py`, `registry.py` and `opencg_shared/config.py` (design D1)

## 1. The reference architecture

- [x] 1.1 Read `openspec/changes/archive/2026-11-27-add-foundation/design.md` and `docs/ARCHITECTURE.md`; list the reference architecture's layers and where openCG implements each
- [x] 1.2 In `docs/ARCHITECTURE.md`, add "## The reference architecture" after the opening paragraph and before "## The retrieval pipeline": one short paragraph, a Mermaid `flowchart` of the layers, then a table (layer, purpose, openCG component, state: built / planned with a `ROADMAP.md` link / not planned with a reason). Leave the other sections unchanged
- [x] 1.3 In `openspec/project.md`, point "Reference architecture" at `docs/ARCHITECTURE.md#the-reference-architecture` instead of `docs/reference-architecture/`
- [x] 1.4 `grep -rn "docs/reference-architecture" README.md CONTRIBUTING.md docs openspec/project.md` returns nothing; `make check-docs` passes

## 2. Connector guide

- [x] 2.1 Write `docs/CONNECTORS.md` following `docs/STYLE.md`: an H1 and a paragraph naming the reader (someone adding a source type) and the outcome; how a sync works (discover, list changes since a cursor, fetch, chunk, metadata) with a Mermaid sequence diagram; the `Connector` methods and class hooks with a signatures-only skeleton; numbered steps to implement, register in `CONNECTORS` (and drop any `DEFERRED` entry), test with `check_connector_contract` and `FixtureConnector`, and propose it through OpenSpec; a rules table (rule, why, what enforces it) per the "Connector rules are stated" requirement; links to `connectors/git.py` as the worked example and to the source settings in `docs/OPERATIONS.md`
- [x] 2.2 Add `services/ingestion/tests/test_connector_guide.py`: find the repo root from `__file__`, read the guide, collect every public method and classmethod defined in `vars(Connector)` (abstract or not; skip properties, dunders and the lifecycle helper `close`) plus `CONNECTORS` and `check_connector_contract`, and assert each appears in backticks; the failure message names the missing ones
- [x] 2.3 `uv run --package opencg-ingestion pytest services/ingestion/tests/test_connector_guide.py -q` passes; deleting one method name (an abstract one and a default one such as `chunk`) from a scratch copy of the guide makes it fail (check by hand, don't commit)

## 3. Model provider guide

- [x] 3.1 Write `docs/MODEL_PROVIDERS.md` following `docs/STYLE.md`: an H1 and a paragraph naming the reader (someone connecting openCG to another model server) and the outcome; capabilities, adapters and the registry explained with a table of today's adapters and the capabilities each serves; the protocol for each capability with a signatures-only skeleton; numbered steps to implement, register in `CLIENTS` and `ADAPTER_CAPABILITIES`, test with recorded responses through a mocked transport, and select with `providers.<capability>.adapter`; a rules table per the "Provider adapter rules are stated" requirement; a note that a new capability needs an OpenSpec change; links to `openai_compatible.py` as the worked example and to "Choosing model providers" in `docs/OPERATIONS.md`
- [x] 3.2 Add `services/pipeline/tests/test_model_providers_guide.py`: read the guide, collect the public methods and properties of `EmbeddingProvider`, `ChatProvider` and `Reranker`, plus `CLIENTS`, `ADAPTER_CAPABILITIES` and every key of `ADAPTER_CAPABILITIES`, and assert each appears in backticks
- [x] 3.3 `uv run --package opencg-pipeline pytest services/pipeline/tests/test_model_providers_guide.py -q` passes

## 4. Links and checks

- [x] 4.1 `README.md` Documentation table: one shared row, "Extending openCG: writing a connector or a model provider adapter", linking `docs/CONNECTORS.md` and `docs/MODEL_PROVIDERS.md` (the table has 11 rows and `check-docs` caps README tables at 12)
- [x] 4.2 `CONTRIBUTING.md`: link both guides from "Project conventions"; `docs/STYLE.md`: add "extension guides (connectors, model providers)" to the `docs/*.md` row
- [x] 4.3 `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md`: add CONNECTORS and MODEL_PROVIDERS to the `docs/` line in "Where stuff lives", identically in all four
- [x] 4.4 `CHANGELOG.md` `[Unreleased]` → `Added`: the reference architecture section and the two guides
- [x] 4.5 `make check-docs`, `make check-agent-guides`, `make check-roadmap` and `make ci-static` pass

## 5. Live stack and archive

- [x] 5.1 `make smoke` and `make e2e` against the live stack pass unchanged (this change touches no running code; the run confirms it) (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)
- [ ] 5.2 Walk `docs/CONNECTORS.md` and `docs/MODEL_PROVIDERS.md` end to end against `main` and fix any step that doesn't match the code
- [x] 5.3 `openspec archive add-contributor-guides`, delete the item from `ROADMAP.md` in the same pull request, and run `make check-roadmap` (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 0.1 Owner approval | the owner merged the change in #74, and its roadmap item was already `in-progress` |
| 5.1 Smoke and e2e | Covered by CI run 49646261738 |
| 5.2 Walk the connector and provider guides against the code | Carried to roadmap `run-live-stack-checks` |
| 5.3 Archive | Done |
