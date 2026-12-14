# Writing a connector

This guide is for someone adding a new source type to openCG, such as a wiki, a file share or an internal API. By the end you will have a connector class that the ingestion service can run on a schedule, a test that proves it keeps the rules, and a clear path to proposing it. To configure a source that already exists, see [Configured sources and schedules](./OPERATIONS.md#configured-sources-and-schedules) instead.

## How a sync works

A connector answers one question: what is in this source, and what changed since last time? The ingestion framework asks it, then does everything else: it checks classification, writes the catalogue, embeds the chunks, builds the graph and records the position. The connector never writes to a store.

Each run goes through the same steps. The framework runs the connector's methods in a worker thread, so a slow clone or API page never blocks the ingestion service.

```mermaid
sequenceDiagram
  participant F as Framework
  participant C as Your connector
  F->>C: list_changes(cursor)
  C-->>F: changed items, deleted URIs, next cursor
  loop each changed item
    F->>C: fetch(ref)
    C-->>F: Document, or None to skip
    F->>C: metadata(document)
    C-->>F: attributes and a classification key
    F->>C: chunk(document)
    C-->>F: which chunker to use
  end
  F->>F: write, embed, tombstone deletions, save the cursor
```

The cursor is any string that means "I have seen everything up to here", such as a commit SHA or a timestamp. The first run passes `None`, and your connector must then list the whole source. A connector with no cheap way to ask for changes can skip the cursor entirely: the default `list_changes` lists everything each time, and the framework skips items whose content hash has not changed.

## What a connector provides

A connector is a subclass of `Connector` in `services/ingestion/src/opencg_ingestion/connectors/base.py`. It sets class attributes (`name` and `options_model` are required) and implements the methods below.

| Member | Required | What it does |
|---|---|---|
| `name` | Yes | The connector's name, used as the URI scheme and as `connector:` in `opencg.yaml` |
| `options_model` | Yes | A Pydantic model that validates the source's `options` block |
| `secret_names` | No | The secrets the source must declare; startup fails if one is missing |
| `sweeps_removed` | No | Set it to `True` when a complete listing lets the framework tombstone documents the run did not write |
| `uri_prefix_for(source)` | Yes | A classmethod: the prefix of every URI the source owns, worked out from its settings with no network call |
| `validate_source(source)` | No | A classmethod: extra startup checks; raise `ValueError` naming the field |
| `sensitive_strings(source)` | No | A classmethod: values to hide in error messages. The default hides string options of four characters or more |
| `discover()` | Yes | Every item the source holds now, as `ItemRef` values |
| `list_changes(cursor)` | No | What changed since `cursor`, as a `ChangeSet`. The default lists everything |
| `fetch(ref)` | Yes | One item as a `Document`, or `None` to skip it |
| `chunk(document)` | No | Which chunker to use, as a `ChunkPlan`. The default picks code or text from the file extension |
| `metadata(document)` | No | Catalogue attributes and a `classification_key`. The default copies the document's metadata |
| `close()` | No | Releases anything the connector holds; the framework calls it when the run ends |

A connector is built for each run and used as a context manager, with `self.source`, `self.cfg`, `self.secrets` and `self.options` ready to use. This skeleton shows the shape, with bodies left out:

```python
from opencg_ingestion.connectors.base import (
    ChangeSet, Connector, Document, DocumentMetadata, ItemRef, Source,
)


class WikiConnector(Connector):
    name = "wiki"
    options_model = WikiOptions          # your Pydantic model
    secret_names = frozenset({"token"})

    @classmethod
    def uri_prefix_for(cls, source: Source) -> str: ...

    def discover(self) -> list[ItemRef]: ...

    def list_changes(self, cursor: str | None) -> ChangeSet: ...

    def fetch(self, ref: ItemRef) -> Document | None: ...

    def metadata(self, document: Document) -> DocumentMetadata: ...
```

## Add a connector

Do these in order. Each step says how to tell it worked.

1. **Propose it.** A new connector is a feature, so it goes through the OpenSpec workflow in [`CONTRIBUTING.md`](../CONTRIBUTING.md) and gets a roadmap item first. You are done when `openspec validate <change-name> --strict` passes.
2. **Create the module** at `services/ingestion/src/opencg_ingestion/connectors/<name>.py` with an options model and a `Connector` subclass. Read [`git.py`](../services/ingestion/src/opencg_ingestion/connectors/git.py) first: it is the worked example, and it shows a cursor, deletions and secrets handling together.
3. **Choose the URI prefix.** Every item's URI is `<name>://` followed by something that identifies the source, ending in `/`. Return it from `uri_prefix_for`. Every `ItemRef` and every `Document` URI must start with it.
4. **Implement `discover`, `fetch` and `metadata`.** Give each `Document` a `source` equal to `self.name`, a `source_uri` equal to its `ItemRef` URI, an `entity_id` from `stable_entity_id(self.tenant, uri)`, and a `content_hash` from `content_hash(bytes)`. Set the `classification_key` in `metadata` to whatever the source calls the item's sensitivity, or `None`.
5. **Add `list_changes`** if the source can tell you what changed. Return the new cursor, the URIs deleted since the old one, and `complete=True` only when the listing covers the whole source.
6. **Register it** in `CONNECTORS` in [`connectors/registry.py`](../services/ingestion/src/opencg_ingestion/connectors/registry.py). If the name is in `DEFERRED`, remove that entry. You are done when `GET /connectors` on the ingestion service lists it.
7. **Test it** with `check_connector_contract` (see below), plus tests for your own parsing. You are done when `uv run --package opencg-ingestion pytest services/ingestion/tests -q -k <name>` passes.
8. **Document the source's options** in [`OPERATIONS.md`](./OPERATIONS.md#configured-sources-and-schedules), next to the other connectors. Do not repeat them here.

## Rules every connector keeps

These rules protect data that a connector cannot see the effects of. The framework enforces most of them, so breaking one shows up as a skipped document or a failing run, not as a silent leak.

| Rule | Why | What enforces it |
|---|---|---|
| A document whose classification key is not in the source's `classification_map` is skipped and counted, never ingested at a weaker label | A new sensitivity label in the source must not become readable by everyone | `resolve_classification` in `sources.py`; the run's skip counts include `unmapped_classification` |
| Every URI starts with the source's prefix, and every deletion stays under it | One source must never tombstone another source's documents | The framework skips items outside the prefix and fails the run on deletions outside it; `check_connector_contract` checks the listing |
| Secrets arrive as references (`{env: VAR}` or `{file: PATH}`) and are read from `self.secrets`; never store or log a value | A key in a log or the catalogue is a leaked key | The config loader rejects literal secrets; the framework redacts values from errors, and `sensitive_strings` covers option values |
| Blocking work (network, disk, a subprocess) stays inside the five methods | The framework runs them in a worker thread; work started elsewhere can block the event loop | Code review; the framework's thread hand-off |
| `chunk` picks a chunker and never chunks the text itself | Two chunkers (code and text) already carry the token and heading rules | `ChunkPlan` allows only `"code"` and `"text"`; the contract check requires a `ChunkPlan` |
| `fetch` returns the same `content_hash` for unchanged content, and `entity_id` is stable | Re-ingesting must not duplicate or re-embed | `check_connector_contract` fetches twice and compares |
| `list_changes(None)` is a complete listing | The first run has no cursor to lean on | `check_connector_contract` |

## Test your connector

Every connector's tests reuse `check_connector_contract` from `opencg_ingestion.connectors.testing`. It checks the URI prefix, duplicate and out-of-prefix URIs, the first listing, an unchanged cursor, and each fetched document's identity, hash, chunk plan and JSON-safe attributes. It raises `ContractError` naming the first rule that broke.

```python
from opencg_ingestion.connectors.base import Secrets
from opencg_ingestion.connectors.testing import check_connector_contract


def test_wiki_meets_the_contract(source, cfg):
    with WikiConnector(source, cfg=cfg, secrets=Secrets()) as connector:
        check_connector_contract(connector, tenant=cfg.tenant)
```

A passing test finishes with no output and no exception. To exercise the framework without writing a real source, the same module has `FixtureConnector`, an in-memory connector that tests configure with a `FixturePlan`. Tests must not reach the network: serve your source from a local fixture, a recorded response or a temporary repository (`make_git_repo` builds one).

## Keeping this guide accurate

A test, `services/ingestion/tests/test_connector_guide.py`, fails when this page stops naming a public method of `Connector`, `CONNECTORS` or `check_connector_contract`. If you change the interface, update this page in the same pull request.
