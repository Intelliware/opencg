# Adding a model provider adapter

This guide is for someone connecting openCG to another model server, such as a hosted API or an inference server with its own wire format. By the end you will have an adapter that the pipeline and ingestion services can use for an existing job (embeddings, chat or reranking), tests that never touch a real server, and a line of configuration that selects it. To choose among adapters that already exist, see [Choosing model providers](./OPERATIONS.md#choosing-model-providers) instead.

## Capabilities, adapters and the registry

openCG calls models for three jobs, called **capabilities**: `embeddings` (every chunk and every query), `chat` (knowledge-graph extraction and document understanding) and `rerank` (scoring candidates against a question). Each capability has an endpoint in `opencg.yaml`: a base URL, a model, an optional key and a provider label.

An **adapter** is the client class that speaks one server's wire format for one capability. The **registry** maps each pair of adapter name and capability to its class, so call sites ask for "the chat model" and never import a client. The adapters today:

| Adapter | Capabilities | Class (in `services/pipeline/src/opencg_pipeline/`) |
|---|---|---|
| `ollama` | `embeddings`, `chat` | `OllamaEmbeddings` and `OllamaChat` in `providers.py` |
| `openai-compatible` | `embeddings`, `chat` | `OpenAICompatibleEmbeddings` and `OpenAICompatibleChat` in `openai_compatible.py` |
| `rerank-api` | `rerank` | `RerankApiClient` in `providers.py` |

Two tables must agree. `CLIENTS` in `registry.py` maps `(adapter, capability)` to a class. `ADAPTER_CAPABILITIES` in `packages/shared-py/src/opencg_shared/config.py` says which capabilities each adapter may serve, so the config loader can refuse a bad pairing at startup. A test fails if they differ.

## What an adapter implements

Each capability has a protocol in `providers.py`. Your class does not inherit from it; it only has to have the same members. Every adapter has the two read-only properties `model` and `provider`, and an async `close()` that releases its HTTP client.

| Capability | Protocol | Method | Returns |
|---|---|---|---|
| `embeddings` | `EmbeddingProvider` | `embed(text)` | `EmbeddingResult`: the vector, `tokens_in`, model, provider, cost |
| `chat` | `ChatProvider` | `chat(system=, user=, response_schema=)` | `ChatResult`: the reply text, `tokens_in`, `tokens_out`, model, provider, cost |
| `rerank` | `Reranker` | `rerank(query, documents)` | `RerankResult`: one score per document, in the order sent, `tokens_in`, model, provider, cost |

The registry builds your class with the keyword arguments `base_url`, `model`, `api_key`, `provider` and `timeout`. This skeleton shows an embeddings adapter, with bodies left out:

```python
class AcmeEmbeddings:
    def __init__(
        self, *, base_url: str, model: str, api_key: str | None, provider: str, timeout: float
    ) -> None: ...

    @property
    def model(self) -> str: ...

    @property
    def provider(self) -> str: ...

    async def embed(self, text: str) -> EmbeddingResult: ...

    async def close(self) -> None: ...
```

## Add an adapter

Do these in order. Each step says how to tell it worked.

1. **Propose it.** A new adapter is a feature, so it goes through the OpenSpec workflow in [`CONTRIBUTING.md`](../CONTRIBUTING.md) and gets a roadmap item first. You are done when `openspec validate <change-name> --strict` passes.
2. **Write the client module** in `services/pipeline/src/opencg_pipeline/`. Read [`openai_compatible.py`](../services/pipeline/src/opencg_pipeline/openai_compatible.py) first: it is the worked example, with strict response parsing, usage handling and the span and error helpers from `providers.py`.
3. **Follow the rules** in the next section. Reuse `_start_model_span`, `_finish_model_span` and `_fail_model_span` from `providers.py` so spans, tokens, cost and error counts come out the same for every adapter.
4. **Register the class** by adding `("<adapter>", "<capability>")` to `CLIENTS` in [`registry.py`](../services/pipeline/src/opencg_pipeline/registry.py), and the adapter's name with its capabilities to `ADAPTER_CAPABILITIES` in `opencg_shared/config.py`. You are done when `test_registry_and_config_list_the_same_adapters` passes.
5. **Test it** with recorded responses (see below). You are done when `uv run --package opencg-pipeline pytest services/pipeline/tests -q -k <adapter>` passes.
6. **Add the adapter to the operator docs:** a row in the adapter table under [Choosing model providers](./OPERATIONS.md#choosing-model-providers), and its name in this guide's table.
7. **Select it** in `opencg.yaml` with `providers.<capability>.adapter`:

   ```yaml
   providers:
     embeddings:
       adapter: acme
       provider: acme
       base_url: https://models.example.com/v1
       model: <model-name>
   ```

   Start the stack and watch the service log: it names the adapter and the `provider:model` pair the first time it builds each client.

## Rules every adapter keeps

These rules keep token accounting, cost, error metrics and secrets the same whichever adapter runs. Most are enforced by tests you can copy from the existing adapters.

| Rule | Why | What enforces it |
|---|---|---|
| Report tokens from the response's usage; where the server gives none, estimate (a quarter of the characters, as the existing adapters do) | Every model call is token-accounted, and the audit row and cost depend on it | The span helpers set `tokens_in`, `tokens_out` and cost; tests assert them against recorded bodies |
| Emit one `model.embed`, `model.chat` or `model.rerank` span per call, with `provider` and `model` attributes | Traces show every model call in the stage that made it | `_start_model_span` and `_finish_model_span`; tests read an in-memory span exporter |
| Count failures in `opencg_provider_errors_total` | Operators alert on provider errors by label | `_fail_model_span` and `provider_error_code`; a test asserts the counter moves |
| Raise `ProviderResponseError` (or a subclass) when a 200 response is malformed: wrong shape, missing or non-finite numbers, the wrong number of vectors | A bad body must fail loudly, not become a zero vector or a missing score | Your own parser, with one test per bad shape |
| Send the key only to your own `base_url`, and never log it or put it in an error or span | A key sent elsewhere or logged is a leaked key | Build the `Authorization` header on the adapter's own HTTP client; tests check the request headers, and review checks that no log, error or span holds the key |
| Make no call at import or construction time | Services build clients at startup, including when no model is reachable | Code review; the registry builds clients without sending anything |

## Test your adapter

Test with recorded responses replayed through a mocked HTTP transport. The existing tests use `respx`, which refuses any request that no route matches, and keep the bodies in `services/pipeline/tests/fixtures/providers/`. A file is either captured from a throwaway local server or transcribed from the vendor's documentation, and says which at the top.

Cover, at least: a good response, every malformed shape you reject, a 4xx and a 5xx status, a timeout, the tokens you report, the span, and the error counter. See [`test_openai_compatible.py`](../services/pipeline/tests/test_openai_compatible.py) for a complete set.

No test, check or default configuration may call a paid provider. A test that needs a real server belongs in a manual checklist with the exact command, not in `make` targets or CI.

## Adding a new capability

This guide covers a new adapter for a capability openCG already calls. A model job openCG does not call today, such as image understanding or speech, needs config, call sites, metrics and a specification. Propose it as its own OpenSpec change with a roadmap item, following [`CONTRIBUTING.md`](../CONTRIBUTING.md).

## Keeping this guide accurate

A test, `services/pipeline/tests/test_model_providers_guide.py`, fails when this page stops naming a member of the three protocols, `CLIENTS`, `ADAPTER_CAPABILITIES` or a registered adapter. If you change the interface or add an adapter, update this page in the same pull request.
