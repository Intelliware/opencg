## Why

Roadmap item `improve-retrieval-basics` (Now band, the first improvement in the benchmark programme, after `add-benchmark-harness`). Retrieval loses accuracy for avoidable reasons:

- **Keyword search:**
  - it uses Postgres's `'simple'` text-search configuration, so "rates" never matches "rate";
  - it searches whole-file parent rows alongside their own chunks, so one long file can fill several of the top-k places with near-duplicate text.
- **Embeddings:**
  - they skip the task prefixes `nomic-embed-text` was trained with (`search_query:` and `search_document:`);
  - a chunk is embedded with no title or heading context, so a chunk from the middle of a policy doesn't say which policy it belongs to.
- **Access control after the cut:** the entitle stage runs after the top-k cut, with no backfill, so a restricted user gets fewer fragments than an entitled one. On the Juniper Bay corpus, where about a third of documents are confidential, `demo-reader` often gets well under `top_k`.
- **`filters`:** it is accepted by the MCP tool and the pipeline, then silently ignored.
- **Usage in the tool result:** `retrieve_for_context` serialises the whole response, per-stage usage included, into the text the model reads. That spends tokens on telemetry and makes openCG's arm pay a cost the plain-RAG arm doesn't.

Each is small. Together they are the cheapest accuracy openCG can gain before reranking, answerability or the graph. The harness (`add-benchmark-harness`) measures each one, under its keep rule.

## What Changes

- **Keyword leg:**
  - searches chunk rows only (`parent_entity_id IS NOT NULL`), as the dense leg already does;
  - uses an English text-search configuration with title and body weighted, through a stored generated column and its GIN index (new init script `080_retrieval_fts.sql`, checked by `/readyz`);
  - matches any of the query's terms, and ranks chunks containing more of them first.
- **Embedding profile:**
  - documents are embedded as `search_document: <title>\n<heading path>\n\n<chunk>`;
  - queries are embedded as `search_query: <query>`.

  The prefixes and template are configuration (`embeddings.profile`), with a `nomic-v1` default. The stored chunk text and the fragment text are unchanged; only the embedded text changes. Each Qdrant point records its profile's name and a fingerprint of its document prefix and template, and retrieval counts hits from another or an edited profile, so a half re-embedded index is visible.
- **Document title and heading path:**
  - **title:** the front-matter `title` (or the first `# ` heading) becomes the document's title, with the file path as the fallback;
  - **heading path:** the text chunker records each chunk's Markdown heading path (`Mandate > Services`).
- **Entitlement before the cut:**
  - the hybrid stage returns up to `top_k × retrieval.entitle_overfetch` fused candidates (default 3, capped at 200);
  - the entitle stage decides them all in one OPA call, as today, and keeps the first `top_k` allowed;
  - the span records how many were short.
- **Working `filters`** with a declared set of keys:
  - `source` and `classification` (a string or a list);
  - applied to both legs before ranking;
  - an unknown key is rejected with `invalid_arguments`, not ignored.

  Filters only narrow the search: entitlement still applies.
- **Usage out of the model's context:**
  - `retrieve_for_context`'s text content carries `correlation_id` and `fragments` only;
  - the usage envelope moves to the tool result's `_meta` (`opencg/usage`), which MCP clients don't pass to the model;
  - the pipeline's HTTP response and the audit row are unchanged.
- **One switch per fix** in `opencg.yaml` (`retrieval.basics.*`), all on by default once kept. The benchmark can then run each fix as its own ablation row on one build.

## Deviations from the roadmap

- **One evaluation-set decision, not one per fix.** The item's Scope asks for "one benchmark row per fix". The harness's design (D9, D16 S8) prices an evaluation-set row at about US$200 and 2–3 hours per model. It also counts every keep decision as a look at the evaluation set that inflates it over time. Seven looks would cost about US$1,400 and roughly 35 hours, and would spend seven of the programme's "about a dozen" looks on one item. Instead:
  - every fix gets its own **development-slice** ablation row (A3 with that switch off, against all on), published in the scorecard;
  - the evaluation set is used **once**, for the change as a whole, under the harness's keep rule.

  `filters` and the usage change are correctness and cost fixes that no benchmark question exercises, so they are tested, not screened. The item's Scope is edited to say so (open question 1).
- **Title from front matter.** The Scope names "title and heading path in the embedded text". Ingestion's title today is the file path, which carries little meaning, so this change derives a document title. It is a small addition to the same fix.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `retrieval-pipeline`:
  - "Entitlement enforcement at assembly" gains overfetch and backfill. This requirement is added by `add-identity-and-opa`, so this delta can be archived only after that change is archived (pull request #11).
  - New requirements: hybrid retrieval over chunks with English text search; working `filters`; the query embedding profile.
- `ingestion`: new requirements for the embedded text (profile, title and heading path) and the profile recorded on each vector.
- `mcp-server`: new requirement that `retrieve_for_context` keeps usage out of the text content.

## Impact

- **Code:**
  - pipeline: `stages/hybrid_retrieval.py`, `stages/entitle.py`, `storage/catalog.py`, `storage/vector.py`, `storage/schema.py`, `app.py` (wiring and span attributes), `providers.py` (the embedding profile);
  - ingestion: `chunking.py` (heading path), `markdown.py` (front matter and code fences, shared by the chunker and the connector), `pipeline_runner.py` (embedded text, payload profile), `connectors/git.py` (title);
  - MCP server: `server.ts` (text and `_meta`), `tools.ts` (the `filters` schema);
  - shared: `opencg_shared/config.py` (`embeddings.profile`, `retrieval.entitle_overfetch`, `retrieval.basics.*`) and `opencg.yaml`;
  - `infra/postgres/init/080_retrieval_fts.sql`.
- **Data:**
  - an existing stack applies `080_retrieval_fts.sql` (the readiness check names it);
  - every source must be re-ingested to pick up the new embedding profile. Ingestion IDs are stable, so re-ingesting creates no duplicates. The Juniper Bay corpus takes 12–14 minutes; `docs/OPERATIONS.md` gets a re-embed step.
- **Tests:**
  - the asyncpg fakes for the lexical SQL;
  - the chunker's heading paths;
  - the embedded text;
  - entitle backfill;
  - filter validation;
  - MCP result shape;
  - the smoke check: a restricted persona gets `top_k` fragments where enough allowed documents exist.
- **Docs:** `docs/MCP.md` (usage in `_meta`, the `filters` keys), `docs/OPERATIONS.md` (re-embedding, the init script), `docs/ARCHITECTURE.md` (the retrieval stages) and `CHANGELOG.md`.
- **Benchmark (`add-benchmark-harness`):**
  - **A3's tool result** gets shorter and loses usage, which the harness already ignores;
  - **candidate recall** from the audit row now covers up to three times as many candidates. The harness's ranked recall@k is unaffected, but its "any candidate" recall widens. The scorecard notes the change;
  - **A2** copies `retrieve_for_context`'s input schema word for word, so its copy of `filters` is updated to the declared keys.
- **Roadmap neighbours:**
  - `add-benchmark-harness` must ship first (its baseline is this change's reference row);
  - `add-rerank-and-compression` reranks the larger candidate set this change produces;
  - `add-document-links` owns front matter as metadata and links. This change reads only the `title`, and leaves the rest of the front matter in the first chunk;
  - `add-supersession-aware-retrieval` and `add-graph-enriched-retrieval` build on the same stages and are untouched here.
