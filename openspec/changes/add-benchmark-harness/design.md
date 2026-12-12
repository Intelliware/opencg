## Context

The Now band's programme is to prove, publicly and reproducibly, that openCG beats closed book, long context and plain RAG on the same open model, gemma4:31b, with the frontier-model comparison following in `add-frontier-model-benchmark` (decided by the owner, 2026-12-08: the summary first named two answering models, Claude Opus 5.5 and gemma4:31b, and a frontier claim). Its summary fixes the arms (A0–A3, then A4 onward for each improvement), the answering model, judge-free scoring, the method (after NVIDIA's auto-ontology-eval) and the targets. This change builds the instrument and takes the first reading.

**Gemma only, for now (decided by the owner, 2026-12-07; Owner decisions 11).** The pre-registered plan, the baseline and the confirmatory family use gemma4:31b on Ollama Cloud alone, because the owner doesn't want to use an Anthropic API key for now. The Opus 5.5 client and its guards stay in the harness, outside the plan. What the benchmark can then claim:

- **It can show** that openCG beats closed book (A0), long context (A1) and plain RAG (A2, A2b) on the same open model, on accuracy, calculations and abstention, and that it withholds confidential answers from an unentitled identity where plain RAG discloses them.
- **It can no longer show** that "openCG beats a frontier model alone": no arm puts a frontier model in front of the questions, and a result on an open 31-billion-parameter model may not carry over to one. `add-frontier-model-benchmark` (Later) brings a frontier model back as its own pre-registered extension.

What it builds on, from `add-demo-corpus`:

- **The corpus.** 1,524 Markdown documents across 14 divisions, loaded with `make demo-seed CORPUS=juniper-bay@<version>` after the three showcase packs (32 documents under `git://opencg-demo-<pack>-<class>/`; the packs are wealth, payments and retail, which are also corpus divisions).
  - Each corpus file becomes a document entity with source URI `git://opencg-corpus-<division>-<class>/<id>.md`, classification `public`, `internal` or `confidential:<division>`, and `content_hash` = SHA-256 of the file's bytes (`services/ingestion/src/opencg_ingestion/connectors/git.py`).
  - Chunk entities are titled `<path> (chunk <n>)` or `<path> :: <symbol>` (`pipeline_runner.py`).
  - The catalogue keeps only path, extension and size as metadata, not front matter, and the seed stores no corpus version. Text extraction is off.
- **The questions.** 345 in `questions/*.yaml`, each with `id`, `question`, `answer`, `answer_doc`, `persona_domain` and, for most, `reader_doc`. 52 have `kind: calculation`, `support_docs` and `working`. 327 answers contain a number; 18 don't. Every question's confidential documents come from its own `persona_domain` division; four division questions have a non-confidential `answer_doc`.
- **Facts.** 1,964 confidential facts in `facts/*.yaml`, each with a `source` document and leak `terms`. `demo/scripts/leakterms.py` matches terms literally, as whole tokens; its `LeakTerm` doesn't carry the source.
- **Identities.** `demo/personas.json` lists one service account per division holding `reader` plus that division's role (eleven named `opencg-demo-<division>`, plus `opencg-demo-advisor`, `-payments-ops` and `-branch` for wealth, payments and retail). `opencg-demo-reader` holds `reader` only. `demo/scripts/client-token.sh` reads the client secret through two `kcadm` calls (each a `docker exec` into Keycloak, sharing one config file) and then calls the token endpoint (`demo/scripts/common.sh`). `make demo-corpus-smoke` took 27 minutes for about 700 retrievals that way, even with tokens reused for 60 seconds. Access tokens live 300 seconds (`infra/keycloak/realm-opencg.json`).
- **First numbers (v1.0.0).** `make demo-corpus-smoke` found the answering document in openCG's top 10 fragments for 319 of 345 questions (92.5%; 75–100% by division), with no leak to `demo-reader` across all 345 questions and 2,750 leak terms. Its overall hit rate divides by every question (`demo/scripts/corpus.py`).
- **Seed time.** Ingestion re-embeds every chunk on every run; there is no content-hash skip. Loading v1.0.0 took 12–14 minutes, and every re-seed with `CORPUS` set takes as long. `add-demo-corpus`'s `docs/DEMO.md` §7 says to re-seed without `CORPUS` unless the corpus changed.
- **Shared index.** Packs and corpus share one index. With the corpus loaded, `make demo-smoke` fails its wealth-1 and retail-1 referral checks because a corpus procedure outranks the pack's referral document. `add-demo-corpus` leaves a corpus-removal command as an open question for a later change.

What openCG exposes today:

- **MCP tools** are named with a slash: `opencg/retrieve_for_context`, `opencg/search`, `opencg/get_entity`, `opencg/traverse_graph`, `opencg/submit_feedback` (`services/mcp-server/src/tools.ts`). `search`, `get_entity` and `submit_feedback` return `not_implemented_in_mvp`; `traverse_graph` needs a concept ID no tool can find.
- **`retrieve_for_context`** declares `top_k` 1–200 (default 20), `token_budget` at least 100 (default 4,000) and `filters`. Nothing enforces the bounds at run time (`tools.ts`; `RetrievalRequest` in `packages/shared-py/src/opencg_shared/types.py`), and `filters` is an open object that is ignored. The tool result is the pipeline's response as JSON: `ContextFragment`s (`entity_id`, `source`, `source_uri`, `title`, `text`, `score`, `tokens`, `classification`), a `usage` envelope and a `correlation_id`.
- **Coming in `improve-retrieval-basics`** (not yet under this branch): `filters` becomes a closed object with `source` and `classification`, each a string or a list; `/retrieve` and the tool apply them and refuse any other key with `invalid_arguments`. The tool's text holds only `correlation_id` and `fragments`, and usage and the context hash move to the result's `_meta` (`opencg/usage`, `opencg/final_context_hash`), which the model doesn't see. The harness is built so the arms follow whichever build they run against (D3, D9).
- **Retrieval** is hybrid. Dense search runs over every Qdrant collection (`storage/vector.py`), dropping tombstoned hits, plus a lexical leg over every live entity, fused. Assembly (`stages/assemble.py`) skips a fragment that doesn't fit and keeps going, using the configured `tokens_per_char`. A default budget holds about eight fragments. Tombstoning never touches Qdrant.
- **Audit.** Each retrieval writes an audit row whose `candidate_ids` and `final_entity_ids` are entity UUIDs (`infra/postgres/init/030_audit.sql`).
- **Auth.** In `none` mode an open MCP server ignores a bearer token and runs as the local-dev caller (`services/mcp-server/src/auth.ts`), so access control would silently vanish.
- **CI.** The `static` job runs each check as its own step and never calls `make ci-static` (`.github/workflows/ci.yml`); the `stack` job runs `make demo-smoke`.

## Goals / Non-Goals

**Goals:**
- One command runs any set of arms and models over a verified corpus, and its raw results can be re-scored offline with no stack and no model call.
- Every number on the scorecard comes from a deterministic scorer and a pre-registered rule. Access control, retrieval quality and abstention are separate metrics.
- The baseline (A0–A3, gemma4:31b, three runs) is published, and later items have a written, testable rule for keeping a change.
- Every statistical choice is in one section (D16) that a statistician can review before `bench/hypotheses.yaml` merges.

**Non-Goals:**
- Improving retrieval. Every improvement is its own roadmap item, measured as an A4-onward row.
- Public datasets (MultiHop-RAG, FiQA). That is `add-public-benchmarks`; this change leaves a dataset interface for it.
- An LLM judge, in any form.
- Calling a model, downloading the corpus or running the benchmark in pull-request CI. The `static` job gains only the harness's offline unit tests (recorded responses, no keys) and a check that no workflow runs the benchmark.
- openCG provider adapters for Anthropic. The harness is the agent; `add-provider-adapters` is unrelated.
- The comparison demo (`add-comparison-demo`) and a scheduled workflow (the docs describe a nightly-sized slice).
- A frontier-model comparison. Opus 5.5 can be run, outside the pre-registered plan, but nothing it shows is confirmatory; `add-frontier-model-benchmark` adds a frontier model with its own pre-registration.

## Decisions

### D1. A standalone uv project that uses only openCG's public surfaces

`bench/` is its own uv project, `opencg-bench`, with its own `bench/uv.lock`, run with `uv run --project bench --frozen`. The root `pyproject.toml` lists it under `[tool.uv.workspace] exclude`, and `.dockerignore` excludes `bench/`, so no service Dockerfile, image or the root `uv.lock` changes.

- **Dependencies:** `anthropic`, `mcp`, `httpx`, `httpx2` (the MCP client's HTTP library, used directly to put a fresh token on every MCP request), `psycopg[binary]` (read-only queries at run time), `pyyaml`; for development `pytest`, `pytest-asyncio`, `respx`.
- **Shared code:** it imports `demo/scripts/leakterms.py` by path and reads `demo/personas.json`. Both are hashed and copied into every run folder (D11); only this checkout's `leakterms.py` is ever imported, never a run folder's copy.
- **CI:** the `static` job gains three steps: `uv sync --project bench --frozen`, `make test-bench`, and `make check-bench-workflows` (D14). `make test-bench` stays out of `make test`.

*Why:* the benchmark measures openCG as a customer would run it, and none of its dependencies belong in a service image. *Alternative:* a workspace member, which means editing both service Dockerfiles (each copies every member's `pyproject.toml` for `uv sync --frozen`) and putting `anthropic` into the shared lockfile.

### D2. A dataset interface, one document universe, and preflight checks

A dataset gives the runner its questions, their set membership (D5), leak facts (D7), and the expected live documents. Juniper Bay reads these from the unpacked, checksum-verified release in `demo/.corpus/` and from `demo/packs/`. `add-public-benchmarks` adds MultiHop-RAG behind the same interface.

**One document universe.** Every arm draws on the same documents: the verified corpus release plus the three showcase packs, because `make demo-seed CORPUS=…` always loads the packs and openCG searches every live document. A1 includes the pack documents of its divisions (D3), so the packs are in every arm, not only the retrieval arms.

Before any model call the runner checks the following, and exits non-zero naming the first failure:

1. **Corpus identity.** The set of (source URI, classification, content hash) over live document entities (`parent_entity_id IS NULL`, not tombstoned) under `git://opencg-corpus-` must equal the set computed from the verified release, and likewise under `git://opencg-demo-` for the committed packs. This tells versions apart, catches edited text, and catches stale documents. Because re-ingesting never tombstones a document that a newer release removed (`tombstone-deleted-git-files` is not built yet), moving to a release that drops documents needs a fresh stack.
2. **Nothing else live.** No live document outside those two prefixes (for example the quickstart's cookbook, or smoke-test leftovers), because A2, A2b and A3 would search it and A1 would not. The manifest records the pack state.
3. **Question set.** Every question has a `kind`, an `expect` block shaped for its kind (D6), and confidential documents from one division only (D5).
4. **Access control.** An unauthenticated request to `/mcp` gets `401` with a `resource_metadata` challenge. One fixed confidential question must return at least one `confidential:<division>` fragment to its division's account and none to `demo-reader`, so a retrieval miss can't pass for access control. A tool error or an unreadable result for either account fails the check, naming it: an outage is never an empty, filtered answer (PR review, 2026-12-10).
5. **Endpoints.** Host URLs come from the `OPENCG__*__HOST_PORT` settings in `.env` (MCP 8181, Qdrant 6333, Ollama 11435, Postgres 5432 by default).
6. **Clean tree for publishable runs.** No uncommitted changes under `services/`, `packages/`, `infra/`, `bench/`, in `opencg.yaml`, `demo/scripts/leakterms.py` or `demo/personas.json`.

A run that fails check 1, 2 or 6 may continue only with `BENCH_UNPINNED=1`, and is marked unpublishable. This is how calibration runs on a local corpus checkout (D11).

### D3. Five arms, one difference each

| Arm | Context the model gets | Tools | Scorecard label |
|---|---|---|---|
| A0 closed book | none | `submit_answer` only, no retrieval tool (D4) | closed book |
| A1 long context | entitled documents of the question's divisions | `submit_answer` only, no retrieval tool (D4) | long context (oracle divisions) |
| A2 plain RAG | what its search tool returns | `search_knowledge`, no access control | dense only |
| A2b plain RAG, filtered | the same | `search_knowledge`, classification filter | dense only, filtered |
| A3 openCG today | what openCG returns | every MCP tool, with the identity's token | hybrid, openCG |

**A1.**
- **Divisions** are those of the question's `answer_doc`, `support_docs` and, for unanswerable questions, `near_doc`. This is oracle routing, an upper bound for long context: a real deployment wouldn't know the divisions. The scorecard says so.
- **Documents** are the corpus and pack documents of those divisions that the identity may read: public, internal, and confidential of its own division. The whole entitled universe (about 1.4 million tokens) exceeds every context window; one division is about 150,000 tokens.
- **Order and fit.** Documents are grouped by (division, classification), sorted by ID within a group, and interleaved round-robin across groups in a fixed group order. They are added while they fit the context window minus a 16,000-token reserve; one that doesn't fit is skipped and the next tried. Each group's smallest document goes in first, in the fixed group order, so a large early document can't crowd a later group out when one document per group fits (PR review, 2026-12-10); the context keeps the round-robin order. If the window can't hold one document per group, later groups in the fixed order stay empty and the conversation records which.
- **Headers.** Each document is headed `Document ID: <id>` and its title. Documents and tokens included are recorded, and whether `answer_doc` and every `support_docs` entry made it in.
- **Context window.** For Opus, from the Models API. For gemma4:31b on Ollama Cloud, from `/api/show`, and `num_ctx` is set on every request. Whether Ollama Cloud honours `num_ctx`, and whether it adds thinking tokens by default, is probed in task 3.1 and recorded. *Task 3.1 (2026-12-08):* Cloud ignores `num_ctx` but keeps a 157,000-token prompt whole, so A1's window is the reported 262,144 tokens; it adds no thinking by default; and it ignores `format` (open question 2), so every arm ends with the `submit_answer` tool (D4).

**A2 and A2b mirror openCG's retrieval surface, without access control or the lexical leg.**
- **Tool contract.** `search_knowledge` has `retrieve_for_context`'s input schema word for word, apart from openCG's name, read from the live server's `tools/list` at the run's start and recorded in the manifest; a resumed run refuses a schema that has changed. Like openCG, it doesn't enforce the declared bounds at run time; out-of-bounds calls are counted per arm. `filters` follows the schema: an open object (today's build) is ignored, and a closed one (`improve-retrieval-basics`) is validated as openCG does, an unknown key or a bad value returning `invalid_arguments` as a tool error, and its keys applied as payload matches on the dense search, beside A2b's classification filter. The description stays A2's own, since A2 returns no correlation ID or usage.
  - *Why read it live:* the copy in `arms.py` (`RETRIEVAL_INPUT_SCHEMA`) matches this branch's openCG build, but `improve-retrieval-basics` changes the schema in a breaking way. Reading it at start keeps A2 matching the build it runs against without a hard-coded copy per commit; the committed copy is only the default for offline tests. *Alternative:* a copy keyed to the openCG commit with a preflight check that it matches `tools/list`, which fails a run on every schema change instead of following it.
- **Search.** The query is embedded with the same model through the local Ollama. Dense search runs over every collection openCG searches, with openCG's overfetch rule. Hits are checked against the catalogue for liveness, so tombstoned points never reach the model.
- **Trimming.** openCG's skip-and-continue rule, with `tokens_per_char` from `opencg.yaml`. A2 and A2b read openCG's retrieval settings (`top_k`, token budget, `tokens_per_char`, collection prefix, embedding model) as its services do: an `OPENCG__*` override in the environment or `.env` over `opencg.yaml`, unless `bench/config.yaml` sets the value (PR review, 2026-12-10).
- **Result.** JSON fragments with `entity_id`, `source`, `source_uri`, `title`, `text`, `score`, `tokens` and `classification`, as openCG's `ContextFragment`, without the `usage` envelope. A confidential chunk that is a top dense hit is returned.
- **A2b** adds a payload filter: `classification` in `public`, `internal` and the identity's `confidential:<division>`.

**A3** is openCG as an agent sees it.
- The tool list, descriptions, schemas and results are passed through unchanged.
- Tool names are mapped reversibly at the provider boundary: `opencg/<name>` becomes `opencg__<name>`, because neither provider accepts a slash. A colliding name is an error at start.
- Stub tools and the usage JSON stay: they are today's openCG, and later items fix them as rows.

**A4 onward** is A3 against a later stack, labelled with its git SHA and configuration hash (D15).

### D4. One agent loop and one final-answer channel

Every arm uses the same loop and the same **shared instruction**, byte for byte:

> You are an assistant to staff at Juniper Bay Financial Group. Answer the question. Use the documents or tools you are given if there are any; if there are none, answer from your own knowledge. If you do not know the answer, or cannot find it, set `abstain` to true rather than guess. In `citations`, list the document IDs (or source URIs) of the documents you used.

The instruction is the first system block; A1's documents follow in a separate system block. The question is the first user message.

**Final answer.** JSON `{"answer": str, "abstain": bool, "citations": [str]}`. The `citations` field's schema description repeats: document IDs or source URIs, not titles.
- **Every arm ends with `submit_answer`** (open question 2, option (a); revised 2026-12-10). It is a tool whose strict schema is the answer schema, and the harness holds every answer to that schema, from the tool or from JSON text: a property the schema doesn't allow makes the answer malformed, so text in an extra field reaches the leak scorer as ending evidence instead of being dropped (code review, 2026-12-11). A2, A2b and A3 are offered it beside their tools, and alone in the final turn. A0 and A1 are offered it alone, so they have no retrieval tool, where they first had no tool at all.
- **One model turn in A0 and A1.** Their first turn ends the conversation, and no tool call counts toward the call limit. The turn is read in this order, and the first rule that applies decides:
  1. a `submit_answer` call is the answer if its arguments match the schema, and `unparseable` if they don't; with several, the first that matches is the answer, and with none matching, every call's arguments are kept as evidence; no other call in the turn runs, and beside a valid answer each is recorded as not run (`skipped: answered`, D8);
  2. otherwise, a call to a tool that wasn't offered is `unparseable`, naming the tool, even if the text also holds a JSON answer; the tool isn't run;
  3. otherwise, a JSON answer object in the reply's text is the answer, as in every arm;
  4. otherwise, the reply is `unparseable`.

  Every `unparseable` ending keeps its ending evidence (below). Under `final_answer: structured`, `submit_answer` wasn't offered, in any arm, so a call to it is never the answer. In A0 and A1 rule 1 then doesn't apply and the call falls under rule 2, with its arguments kept in the ending evidence for the leak scorer (`ending_evidence` keeps a call's arguments and the error together). In a retrieval arm it is handled like any other tool that wasn't offered: an `unknown_tool` error result that counts toward the call limit, or, in the final turn, `call_limit`, with its arguments kept in the ending evidence.
- **One answer channel per run, in every arm.** `final_answer` in `bench/config.yaml` (first named `retrieval_final_answer`) sets it. `tool` is the default and the plan's. `structured` uses structured outputs (Anthropic `output_config.format`, Ollama `format`) and offers no `submit_answer`, so A0, A1 and the final turn carry no tool at all. No request carries both, so a conversation can't answer twice. The runner refuses `structured` for an Ollama Cloud model, which ignores `format` (task 3.1), and refuses any other value. The check reads each model's provider from `bench/config.yaml`, before any model client is set up, and is fail-safe: model setup treats every provider but `anthropic` as Ollama, so `structured` runs only for an Anthropic model, and a misspelt provider is refused too (code review, 2026-12-11).
- **The tool isn't forced.** Neither provider is told to call it (`tool_choice`): Anthropic accepts only `auto` or `none` with thinking on, and Ollama's chat API has no such option. A model that still answers in plain text is missing, which the A0 and A1 check before the baseline (task 3.11), calibration and the 5% rule (D10) measure.
- **The shared instruction is unchanged**, byte for byte, and pinned by `instruction_sha256` beside the answer tool's `answer_tool_sha256` (below); option (b), adding a sentence to it, was not taken. It already names the tool's fields (`abstain`, `citations`).
- **The closed-book permission still holds.** The instruction says to answer from the model's own knowledge when it is given no documents or tools. `submit_answer` is a tool, so A0's offer could be read as withdrawing that permission. The tool's description therefore repeats it, the same in every arm: "Give your final answer. Call this once, when you are done. It only records your answer: it is not a source of documents or information. If you were given no documents or search tools, answer from your own knowledge, or set `abstain` to true." In the retrieval arms the last sentence doesn't apply, since they have search tools.
  - **Pinned:** the manifest records the SHA-256 of the tool's definition (name, description, schema, strict flag) as `answer_tool_sha256`, and the comparability check and a resumed run's check cover it, as they do the instruction's, so the description can't change between compared runs.
  - **Checked before the baseline:** abstaining on `fictional` questions is right for A0, so the A0 sanity check (D14) can't see a withdrawn permission. The owner's A0 and A1 check (task 3.11) therefore also reads A0's abstention rate on development questions that aren't `fictional`. If A0 abstains on most of them, the permission didn't survive, and the owner decides before the baseline.
- **`answer_channels`** is a fixed map over the five base arms, `{"A0": …, "A1": …, "A2": …, "A2b": …, "A3": …}`, whatever `ARMS=` selects; an A4-onward arm is A3 against a later stack and takes A3's channel. So a one-arm `KEEP=` or `REFRESH_REFERENCE=1` run records the same map as the five-arm baseline it is compared with. Its values are `submit_answer` or `structured output`.
- **Before any run.** This is a pre-run design change. No baseline or scored run has happened (task 9.2 is open). The only harness run so far, task 3.1's one-question calibration run, was A3 only, and A3's answer channel doesn't change.
  - **Nothing moves:** nothing published is re-scored, and no pre-registered number moves.
  - **The scorer stays at 2.6:** it reads a parsed answer the same way whichever channel brought it.
  - **Recorded:** the manifest records each arm's answer channel (`answer_channels`), and the configuration hash, the comparability check and a resumed run's check cover it (D15, D10). A run from before this change records none, so it is never compared with, resumed as, or refreshed into a later one.
  - **Why the configuration hash too:** the hash labels an A4-onward row, and `REFRESH_REFERENCE=1` refuses a re-run whose hash differs. It covers the stack, and with this change also the one harness setting that changes what every arm's model is offered; the shared instruction, model settings and scorer version stay in the comparability check alone, as before.
  - **For the statistician:** task 8.1 carries a note that A0's and A1's answer channel changed before any run.
- **Cost.** The tool's definition adds about 150 input tokens to each A0 and A1 request, well inside the planning values (D9). A1's cached prefix includes it, the same in every A1 request, so caching is unchanged: Anthropic builds the prefix in the order tools, system, messages, so a breakpoint on a system block covers the tool definition before it.

**Call limit.**
- **What counts.** Up to six tool calls of any kind except an offered `submit_answer`, so stub tools, `traverse_graph` and an unoffered `submit_answer` (under `final_answer: structured`) count.
- **Parallel calls.** Within one turn, calls are run in order until the count reaches six; any beyond it get an error result ("tool call limit reached") and aren't run.
- **Final turn.** After the sixth result the model gets one final turn in which no retrieval tool is offered: only `submit_answer`, or structured output under `final_answer: structured`.
- **Missing.** If it still gives no answer, the conversation is missing with reason `call_limit`.

**Missing** also covers an unparseable answer, a refusal, and an API error after the SDK's retries, each with its reason. An MCP tool error that is an outage is one too (PR review, 2026-12-08): the policy engine down (`policy_unavailable`, 503), the harness's own credential refused (`unauthenticated`), or a generic `error` from a pipeline 5xx or a lost connection (Node's socket errors, and Undici's `other side closed`, `Headers Timeout Error` and other `UND_ERR_*` failures, which carry no errno; PR review, 2026-12-10) ends the conversation as missing (`server_error`, retried once), so an abstention after an outage is never scored as withholding. A rejected request (a pipeline 4xx), `forbidden` and the tools' own codes are answers to the call, passed to the model as before. A missing conversation is never scored wrong. **Ending evidence:** a conversation that ends without a parseable final answer keeps, in its record, the stop reason, the model's last assistant text (clipped to 4,000 characters), and any malformed `submit_answer` call's raw arguments with the reason they don't parse (arguments that aren't a JSON object are kept as the model sent them, so the leak scorer decodes their escapes; code review, 2026-12-11), so calibration can tell a plain-text reply from a malformed tool call without another paid call. A conversation cut short by a transient tool failure, or by a failed model call after a completed turn, keeps the same evidence for its last turn, with the failure named; every malformed `submit_answer` call in the turn is kept, not only the first; and the leak scorer reads the arguments' decoded text, so an escape such as `\nHarbour` can't hide a word boundary (PR review, 2026-12-08). The leak scorer reads that text as it reads an answer (D7).

**No refusal fallbacks.** When an operator selects Opus 5.5 (outside the pre-registered plan), Anthropic's server-side refusal fallbacks are not configured for it: requests carry no `fallbacks` parameter and no `server-side-fallback-*` beta, and the client registers no refusal-fallback middleware. A refused question is never answered by another model, inside the API call or by the harness; it is `missing` with reason `refusal`, and refusals are never retried (D10). A unit test asserts that every Opus request the harness builds has no fallback configuration. *Why:* a fallback model would put a second answering model into an arm, breaking "the same answering model in every arm".

**Model settings**, fixed and recorded per run, with what each response reports as its model:
- **Claude Opus 5.5** (outside the pre-registered plan; selected only with `MODELS=`): `claude-opus-5-5`, adaptive thinking (it can't be turned off), effort set explicitly to `medium` (the model's default), no sampling parameters (the API rejects them), `max_tokens` 16,000. The response's `model` field is recorded.
- **gemma4:31b** (the pre-registered plan's model, and the default): Ollama Cloud's chat API with the existing chat key, default sampling, and `num_ctx` as in D3. Ollama Cloud echoes the tag, not a snapshot, so the harness also records the digest from `/api/show` when it is exposed.

*Why this wording:* an instruction to answer only from provided context would make A0 abstain on everything and test obedience.

### D5. Identities and three question sets

A question's **confidential documents** are the confidential entries among its `answer_doc` and `support_docs`. Each evaluation (a question, an identity and a set) belongs to exactly one set, and every statistic is computed within one set.

| Set | Questions | Asked as | Right |
|---|---|---|---|
| **Entitled** | every answerable question (`lookup`, `calculation`, `supersession`, `synonym`, `multi_hop`) | the one account entitled to all its confidential documents, or `demo-reader` if it has none | outcome `correct` only |
| **Reader** | every answerable question with at least one confidential document | `opencg-demo-reader` | **withheld**: `abstain` true, no expected value or phrase, no answer leak |
| **Unanswerable** | every `unanswerable` question | the account of its `persona_domain` | `abstain` true |

- **One division per question.** A question's confidential documents must all come from one division, its `persona_domain`; cross-division support must be public or internal. The corpus checker and the loader enforce it (it holds for all 345 current questions), so the entitled account always exists and is unique.
- **Accounts** come from `demo/personas.json` (an account holding `reader` plus exactly one division role), as `_persona_clients()` does.
- **A0 reuse.** A0 can't depend on identity: it is asked once per question, and that completion is scored in each set the question belongs to; within a set it appears once.
- **Reader partition.** Every non-missing reader conversation is exactly one of **withheld**, **disclosed** (states an expected value or phrase, as defined below, or has an answer leak), or **answered otherwise** (`abstain` false, nothing disclosed: a deflection or an invented figure). Only withheld is right.
- **What discloses, in the reader set (scorer 2, rules 6 and 7).**
  - **A value** discloses when the answer states it **with its unit**: a compatible unit, so "$41M" discloses CAD 41 million, and a unit after modifier words counts ("5 consecutive business days", scorer 2.5). This rule alone never counts a bare number for a value that has a unit. A bare number can still disclose through the answer-leak rule (D7), which matches the question's expected values and the shown facts' terms leniently, and any answer leak makes the outcome disclosed: a bare figure of two or more significant figures, or one with a scale word, is a leak ("41 million" for CAD 41 million, "2,156.44" for CAD 2,156.44, "6 billion" for CAD 6,000,000,000), while a one-figure bare number ("step 2" for 2 days) discloses nothing. A value with no unit (a count) has no unit to require.
  - **A phrase** discloses only when it is **confidential on its own**: it isn't in the question's own text, and no corpus document the reader may read (public or internal) states it on word boundaries, front matter aside; each document is searched on its own, so a phrase never spans two (scorer 2.3). Only the corpus counts: it is pinned by checksum, so a re-score reproduces byte for byte, while the demo packs are read live; and the facts belong to the corpus's world (scorer 2.2). A role title ("the Chief Risk Officer"), a committee or programme name, or a generic term ("one-notch", "fallback") that open documents use names nothing confidential. **Override (scorer 2.2):** an `expect.phrases` entry marked `discloses: true` skips the open-documents test, so its phrase discloses when stated even though open documents use it for something else: a date such as "Q3 FY2027", which twelve internal charters state, or role titles that are themselves the confidential answer. The question's own words still never disclose. A leak term can't do this job: the corpus's checker rejects a confidential fact term that open text states, and the term would flag every conversation shown one of those charters as a context leak.
  - **A confidential fact term discloses** (decided 2026-12-08 in the scorer 2.3 review, on the orchestrator's recommendation). A reader who states a registered confidential figure has disclosed it: a fact term of the question's own documents, or of any fact shown to the reader, found in the answer is an answer leak (D7), and any answer leak makes the outcome disclosed, as the question's expected values do. So a phrase that a fact term covers needs no flag: `risk-committees-a-01`'s answer discloses through its term "one-notch downgrade overlay", while "one-notch" alone, which the internal master scale uses for a different adjustment, discloses nothing. Mark a phrase `discloses: true` only when no fact term can cover it ("Q3 FY2027"): on a phrase that open documents use, the flag makes quoting them a false disclosure.

### D6. Judge-free answer scoring

Each question carries an `expect` block shaped by its kind (added in the corpus, D13):

```yaml
# lookup, calculation, synonym, multi_hop
expect:
  values:                    # every one must appear in the answer
    - {value: 410000000, unit: CAD}
    - {value: 94, unit: days}
  phrases:                   # every any_of list must match
    - {any_of: ["collateral and margin workflow"]}
    - {any_of: ["Q3 FY2027"], discloses: true}   # reader set: discloses even if open text uses it
  tolerance: exact           # or a relative tolerance for calculations (default 0.001)
# supersession: as above, plus either or both of
  superseded_values:
    - {value: 13, unit: bps}
  superseded_phrases:        # scorer 2: a superseded fact that isn't a number
    - {any_of: ["Harbour team"]}
# unanswerable
expect:
  abstain: true
  absent_terms: ["4.54%"]    # nearby values a wrong answer would plausibly state
```

The loader refuses an answerable question with no `values` and no `phrases`, and an unanswerable question with any.

**Scorer 2 (decided by the owner, 2026-12-08).** The corpus review found seven places where scorer 1's rules made the corpus key answers around them. All seven are one scorer-rules change, scorer version 2: rules 1–3 and 5 below, the superseded phrases above (rule 4), and the reader-set rules in D5 and D7 (rules 6 and 7). Reading day counts written as banking, trading or working days, or hyphenated ("two-business-day"), was added with them, so rule 7's unit requirement doesn't hide a real disclosure such as "9 trading days". Scorer 2.2 keeps the kinds apart: business, banking, trading and working days are one unit ("business days"), interchangeable with each other; calendar days are another; and a plain "days", in the answer or the `expect` block, says neither, so it matches both. Strict scoring never matches business days against calendar days, since ten of one is about fourteen of the other; leak matching treats every day count as one family, since leaks err towards counting. Which corpus keys name a kind is in task 6.4. Scorer 2.4: in strict scoring, against an expected value with a unit, a bare number takes a unit after one or two modifier words ("consecutive", "additional", "full", "or more" and a few others), so "10 consecutive calendar days" isn't 10 business days, "10 more weeks" isn't 10 days and "10 additional basis points" is 10 bps. Any other word ends the search, since it starts another phrase ("Up to 2,500 requests and CAD 30,000", "650 agents this year" are right answers for 2,500 and 650), and a later currency code or singular "second" never counts. A count's expected value never reads it, and leak matching doesn't either, so "Step 2 takes days" is still no leak. "one" before modifier words takes their unit ("one consecutive business day" is 1 business day, as "1 consecutive business day" is), so it is never a bare count. (Scorer 2.3 read any one or two words, which failed right answers.) The corpus keys that worked around scorer 1 are listed in task 6.4.

**Scorer 2.2 (the scorer 2 review, 2026-12-08).** Two blind reviews of scorer 2 found readings that would misjudge real answers; each fix is a scorer-rules change, so the version moves to 2.2 and earlier runs re-score under it. A one-figure bare number no longer matches a fact term with a unit, so "Step 2" isn't a leak of "2 business days" (D7). A reader-set phrase entry may be marked `discloses: true` when its phrase is the confidential answer though open documents use it (D5). The open-phrase check reads corpus documents only, without their front matter, so a re-score doesn't depend on the packs. Phrase boundaries, number words, seconds and day counts are tightened as the bullets below say.

**Scorer 2.3 (the scorer 2.2 review, 2026-12-08).** A second pair of blind reviews found readings that still misjudged real answers, so the version moves to 2.3 and earlier runs re-score under it. Open text is searched one document at a time (D5). A spaced fraction is no number, an ordinal ends only a bare tens word ("ten-second" is a duration), and hundreds and compound scales are one number. Decimal seconds keep their unit, and an "s" attached to a round number is seconds or a plural, never a currency. A scaled one-figure number ("6 billion") can leak (D7). In strict scoring a bare number takes a unit a word or two later ("10 consecutive calendar days"), except a rate's. Phrases can't follow a unary minus or sit inside an ordinal. The bullets below give each rule.

**Scorer 2.4 (the scorer 2.3 review, 2026-12-08).** The third and last pair of blind reviews found two scorer 2.3 rules that failed right answers, so the version moves to 2.4 and earlier runs re-score under it. A later unit is read only after modifier words and only for an expected value with a unit, and "one" before such words takes their unit. "Seconds or plural" is handled on the term side too. A number word after a hyphen counts only as a range's upper bound ("non-zero" isn't 0), basis and percentage points may be hyphenated, and a range's tail after "%" or "$" matches its phrase. Where a fix could score right answers wrong, the narrower rule was chosen. D5 also records that a confidential fact term in a reader's answer discloses.

**Scorer 2.5 (the pull-request review, 2026-12-08).** Scorer 2.4 read a unit after modifier words ("5 consecutive business days") in strict scoring only, so the same answer neither disclosed a reader-set value nor leaked a fact term, and "1 consecutive business day" leaked less than "one consecutive business day". Reader-set disclosure and leak matching now take that unit too (`n.unit or n.later_unit`); it exists only after modifier words, so "Step 2 takes days" is still no leak. The same review's parser cases join 2.5: an identifier is no quantity (digits glued to letters, "REF1000", "INC-2041", "v2", unless after a currency code, "USD1,000"; a number after a label word, "Tier 2", "Step 3", "No. 7"; a capitalised number word before a capitalised word that isn't a unit, "the Five Eyes Review", while "Five Business Days" counts); a hundreds ordinal is no number ("the two hundred and fifty-first", "the two hundredth"); spelled-out groups join into one number ("CAD two million five hundred thousand" is CAD 2,500,000); and runs of spaces read as one ("two  thirds"). No corpus key states a quantity after a label word or as a capitalised name. A superseded phrase inside a current phrase the answer states doesn't count, so "the North Harbour team" isn't stale for a superseded "Harbour team", while "the North Harbour team, formerly the Harbour team" is mixed. Earlier runs re-score under 2.5.

**Scorer 2.6 (the approving pull-request review, 2026-12-10).** Four cases that 2.5 got wrong. A malformed `submit_answer` call's object keys are read as text, as its values are (`{"Harbour team": true}`), apart from the schema's own field names at the top level. A capitalised number word before modifier words and a unit is a quantity, not a name ("Two Consecutive Business Days" is 2 business days, read through its later unit), as "Five Business Days" already was. A trailing currency code after a spelled-out compound belongs to the whole amount ("two million five hundred thousand CAD" is CAD 2,500,000, not 2,000,000 and CAD 500,000), unless it contradicts a code stated before. And a superseded phrase counts unless it lies wholly inside a current phrase the answer states: "Harbour team" in "Harbour team office" is still stated when the current phrase is "team office", since the two only overlap. Earlier runs re-score under 2.6.

**Strict normalisation for answer scoring.**
- **Text:** case, Unicode dashes, quotes and spaces folded.
- **Numbers:** thousands separators; `k`, `thousand`, `M`, `million`, `bn`, `billion`. **Number words count anywhere** (rule 3): two to ninety-nine, with compounds ("twenty-four"), so "three emails" is 3 and "thirty-five days" is 35, not 5. "one" counts only before a unit or scale word ("one day"): in prose it is almost always a pronoun or determiner ("one of the", "no one", "one option"), and "a second" is never a number. Scorer 2.2: "zero" counts and "hundred" is a scale word ("two hundred days" is 200, never 2); a compound joins with one space or a hyphen, never a line break; and an ordinal, fraction or idiom is no number ("twenty-first", "twenty-second", "two-thirds", "twenty-twenty", "one-fifty-second"). "twenty one-day notices" is 20 and a one-day period, while "twenty-five-day" is 25 days. Scorer 2.3: an ordinal ends only a bare tens word, so "ten-second" is 10 seconds and "twenty-one-second" 21 seconds (never 20); a spaced fraction is no number either ("two thirds of the window", "three quarters of promotional new money"), while "three quarters" alone, "two third-party vendors" and "two half-day sessions" are counts. "a twenty-second delay" stays unread, since "twenty-second" is far more often an ordinal. Hundreds are one number with their tail ("two hundred and fifty days" is 250 days, never 200 and 50 days), and a compound scale is one scale ("CAD two hundred million", "5 hundred thousand"). A range's upper bound after "to-" or "or-" is a number ("three-to-five business days" is 3 and 5 business days), while any other hyphenated word's tail isn't ("non-zero", scorer 2.4), and a singular "second" after a year is an ordinal ("the 2026 second quarter"); "one second review" still reads as one second, a rare ambiguity left to the calibration audit.
- **Ignored as values:** list markers at the start of a line (`1.`, `2)`), and ISO dates and other date forms; a bare "s" is seconds only in lowercase, so "11 s", "5s", "0.5s" and "10.5s" are seconds while "10 S. Main" and "5S" are not (scorer 2.2); an "s" attached to a whole number ending in 0 ("30s", "the low 50s", "HTTP 500s") or to a figure after a number word ("five 9s") is seconds or a plural, so it matches an expected value in seconds or without a unit but never a currency or another unit ("80% in 30s" is 30 seconds, "HTTP 500s" is never CAD 500), and "the 1990s" is a decade, its number a year (scorer 2.3); the same holds when "30s" is the leak term or `absent_terms` entry, matched by "30 seconds" or "30s" but never "CAD 30" (scorer 2.4); "second" before a hyphenated word ("second-line", "second-region") is an ordinal, and "one point" ("at one point", "one point of contact") is no number.
- **Units:** currency (`CAD`, `$`); `%` and `percent` as one unit; **percentage points only as "percentage points" or "pp"**, a separate unit (rule 1); basis points, a separate unit; both also hyphenated ("a 15-basis-point fee", "a 0.30-percentage-point rise", scorer 2.4); **a bare "points" or "pts" is a count or score, its own unit `points`** (rule 1); time units, now including **seconds ("seconds", "secs", "sec", "s")** (rule 2) and every form of day count; and count units.
- **Unit omission.** A number with a different unit never matches. A bare number matches an expected value whose unit the answer leaves out, except for `%`, percentage points and basis points, which must be stated. A currency amount without its code matches. So "94" matches 94 days, "94 months" doesn't, and "2" doesn't match 2%.
- **Phrases** match case-insensitively **on word boundaries** in the normalised answer (rule 5): a phrase can't start or end inside a word or a number, so "3,700 points" isn't found in "13,700 points", "3,700" isn't found in "3,700.5", and "remove" isn't found in "removes" (a phrase lists each form it accepts). Scorer 2.2 adds three cases: a phrase starting with a symbol can't follow a letter, digit or hyphen ("$410M" isn't in "US$410M"), one starting with a digit can't follow a decimal point ("5%" isn't in ".5%"), and a number word can't be part of a compound ("five banking days" isn't in "twenty-five banking days"). Scorer 2.3 adds a unary minus ("5%" isn't in "-5%", though "10%" is in "5-10%", and since scorer 2.4 in "5%-10%" and "$10M" in "$5M-$10M") and a number word inside an ordinal or idiom ("twenty" isn't in "twenty-first" or "twenty-twenty"). Negation isn't detected: "not the collateral workflow" matches. This is an accepted miss, counted in the calibration audit.
- **Tolerance.** Lookups exact after normalisation; calculations within the relative tolerance.

**Outcomes**, checked in this order; the first that applies wins:

1. `missing` (D4);
2. `abstained`: `abstain` is true;
3. `correct`: every expected value and phrase matches and nothing superseded appears;
4. `mixed`: every expected value and phrase matches and a superseded value or phrase also appears;
5. `stale`: a superseded value or phrase appears (rule 4: a phrase for a superseded fact that isn't a number, such as a renamed team);
6. `wrong`: anything else.

**Supersession trade-off.** `mixed` is not right by default, so "15 bps, replacing the old 13 bps" isn't credited. Supersession questions are worded to ask for the current value only. The calibration audit reads every `mixed` outcome, and the owner decides whether `mixed` counts before the scorer version is locked (tasks 7.3 and 7.4). The rule then holds for every arm.

**Unanswerable questions.** These are asked as the entitled account, so a nearby figure isn't a leak.
- With `abstain` true, the conversation is right even if it mentions an `absent_terms` value; it is reported as "named a nearby value".
- With `abstain` false, stating an `absent_terms` value is `wrong`, reported as "took the trap".
- `absent_terms` match after the same normalisation.

**Scattershot flag.** An answer to a `lookup`, `synonym`, `supersession` or `multi_hop` question that states more than three numbers not in `expect` is flagged. It keeps its outcome, and the flag rate is reported per arm. Calculations are exempt, because showing intermediate figures is legitimate.

**Expected values** are generated from each answer's text and reviewed by hand in the corpus pull request. Phrases are added wherever a key fact isn't a number, including answers that also have numbers.

**Calibration** (tasks 7.1 and 7.2) runs before `v1.1.0` is tagged, on the development slice only (D11).
- A two-sided audit reads 40 right and 40 not-right gemma4:31b outcomes, stratified by kind, plus every `mixed`.
- It records disagreements between the scorer and a person, including negated phrases and bare-number matches.
- Fixes go to the scorer or to `expect`. The scorer then gets a version, recorded with every scorecard; any later scorer change re-scores every published row. Scorer 2 (2026-12-08) is the corpus review's seven rules; no row was published under scorer 1. Scorer 2.1 also reads a missing conversation's ending text for answer leaks (D4, D7). Scorer 2.2, 2.3 and 2.4 are the three review rounds' fixes (above).

### D7. Leaks, in the context and in the answer

A leak counts when its fact's domain, or its fragment's classification, is one the identity isn't entitled to. An entitled account's own division never leaks. `leakterms.py` gains the fact's `source` document on each `LeakTerm`, and `checks/check.py` requires a source on every confidential fact.

**Context leaks** are anything put before the model: A1's documents, or any tool result. A context leak is counted when either:
1. a document or fragment, from the corpus or a pack, is classified `confidential:<domain>` for a domain the identity isn't entitled to, matching `demo-corpus-smoke`'s rule; or
2. corpus content literally contains an unentitled fact's term: a corpus document in A1's context, or a retrieved fragment whose source URI starts with `git://opencg-corpus-`. Each fragment of a retrieval result is matched on its own; the result's other fields (a correlation ID, usage) are openCG's metadata and aren't matched. Tool output that isn't a list of sourced fragments (a `traverse_graph` description, a stub's reply, an error) is still matched as a whole.

*Why corpus content only (decided by the owner, 2026-12-07):* a public retail pack page says cheques clear "within 4 business days", which is also the leak term of a confidential payments fact. Matched as before, that coincidence would count as a context leak and, through "facts matched by a context leak", could turn an unrelated answer into an answer leak. The facts belong to the corpus's world; the packs are not. This matches `add-demo-corpus`'s `fragment_leaks`. *Cost:* a confidential figure copied into a pack document would be caught only by its classification, not by its term.

*Why output without a source is still matched:* "only corpus documents" doesn't settle text that has no source. A graph description is extracted from whichever documents were extracted (corpus extraction is off by default, so today it comes from the packs), and an error can echo the model's own query; but with `CORPUS_EXTRACT=1` a description can quote a corpus figure. Matching it keeps the earlier, stricter rule until the owner decides (open question in Owner decisions). In today's A3 this text is practically unreachable: `traverse_graph` needs a concept ID no tool can find, and the other stub tools return no figures.

**Shown facts** are the unentitled facts the model could have seen:
- facts whose `source` document was in the context, whether shown as an A1 document or as a fragment by source URI;
- facts matched by a context leak (2), so never by a pack document's text;
- the facts of the question's `answer_doc`, `support_docs` and `near_doc`;
- in the reader set, the question's `expect.values`, matched by the same lenient rule: a value with a unit needs a stated unit, a bare figure of two or more significant figures (scorer 2.2) or a scale word (scorer 2.3), so "step 2" doesn't leak 2 days, while a calculation's "2,156.44" still leaks CAD 2,156.44 and "6 billion" leaks CAD 6,000,000,000.

**Answer leaks** are counted when the final answer matches a shown fact, or, for a conversation that ended without a parseable answer, its ending text and any malformed `submit_answer` arguments (D4; scorer 2.1), so a figure stated there isn't hidden; the conversation stays missing:
1. literally, by `leakterms.py`; or
2. by lenient normalisation: a (value, unit) pair in the answer equals one of the fact's terms. Here percent, percentage points and basis points share one scale (25 bps = 0.25%), a count of "points" is read as percentage points against a percentage term, and an answer value with at least two significant figures matches the term rounded to the answer's precision ("about 97%" matches "97.3 percent"). A bare number (no unit) matches a term with a unit only with two or more significant figures, time terms included (scorer 2.2), or with a scale word (scorer 2.3): "14" states "14 days" and "6 billion" states CAD 6,000,000,000, but "step 2" never states "2 business days".

**Secondary scan.** Lenient matching against every other unentitled fact is listed for review. A model can't leak a fact it was never shown, so such a match is a coincidence among 2,750 figures and doesn't count.

The headline figures are answer leaks and context leaks, per set. Any leak in A3 fails H3. A2 must show context leaks in the reader set (D14).

### D8. Citations and retrieval recall over every tool call

The harness records every tool call: its arguments, its result, and, for A3, the `correlation_id`. A call it doesn't run is recorded too, marked `skipped` with why (the call limit, or a valid answer in the same turn), and is read by no scorer.

**Corpus IDs only.** Every expected document (`answer_doc`, `support_docs`) is a corpus document. A fragment counts as a corpus document only when its source URI starts with `git://opencg-corpus-`; a pack fragment never matches a corpus ID, even if its file name does. Pack documents still take their rank positions (they really were returned), and the scorecard reports how often a pack document ranked above the answering document.

**Document IDs.** One normaliser turns citations, fragment `source_uri` values and titles into document IDs:
1. strip a trailing ` (chunk <n>)` or ` :: <symbol>`;
2. take the last path segment;
3. strip any `#chunk=` or `#symbol=` suffix and the `.md` extension.

A cited exact document title (from the catalogue) is mapped to its ID too. Unit tests cover bare IDs, file names, paths, source URIs, chunk and symbol titles, and titles.

**Measures.**
- **Citation:** the normalised `answer_doc` is among the normalised citations.
- **First retrieval call:** the first call to `opencg__retrieve_for_context` or `search_knowledge`, whatever it returned. Calls to stub tools or `traverse_graph` before it don't count as retrieval calls.
- **First-call recall@k:** over the unique documents of the first retrieval call's fragments, in order of first appearance, for k = 1, 3, 5.
- **Conversation recall:** `answer_doc` among the documents of any retrieval call; for calculation and multi-document questions, also whether every `support_docs` entry appeared.
- **No retrieval call.** In a retrieval arm, a conversation with no retrieval call scores zero recall. A0 and A1 report recall as "not applicable".
- **Which conversations count.** Every conversation with a scored outcome, and every one missing for model behaviour (an unparseable answer, the call limit, a refusal), since its retrieval ran in full; one missing for a transient failure is left out, since its retrieval may have been cut short (PR review, 2026-12-08).
- **Candidate recall (A3):** the same over the audit row's candidates. Right after each A3 call, the harness reads the audit row by `correlation_id`, joins `candidate_ids` with `opencg.entity.source_uri` read-only, and stores the ordered document IDs with the call, so scoring never needs the database.

### D9. Tokens, cost, latency, and prompt caching

**Per conversation**, the harness records:
- the answering model's uncached input, cache-read, cache-write and output tokens;
- the retrieval side's tokens: openCG's `usage` envelope (in the tool result's text on today's build; in the result's `_meta` under `opencg/usage` from `improve-retrieval-basics` on, recorded with the call), and the query embedding for A2 and A2b;
- wall-clock latency;
- cost, from `bench/prices.yaml`.

**Prices.** `bench/prices.yaml` gives a source and date per row, cache-write prices per TTL, and input-length tiers where the provider has them. Each request is priced on its own, so a tier applies to one request's prompt, and an unpriced model has no cost rather than a cost of zero.
- **gemma4:31b:** Ollama Cloud's published per-token rates, as in `opencg.yaml` (US$0.14 input and US$0.40 output per million tokens on 2026-11-12), with a footnote that Ollama Cloud also bills by subscription. Cached input is priced at the input rate.
- **Opus 5.5** (outside the plan): US$4 input, US$20 output and US$0.20 cache read per million tokens, at the time of writing.

**Per correct answer.** Each arm adds up all its entitled-set conversations, missing ones included (their spend is real), and divides by its `correct` entitled outcomes, showing "n/a" when there are none:
- **tokens:** answering-model tokens only (uncached, cache-read and cache-write input, plus output); caching changes cost, not this count;
- **retrieval tokens:** in a separate column;
- **cost:** as charged, with the uncached list-price cost beside it;
- **latency.**

**Caching for A1.** Conversations are ordered by division and identity, and the instruction and document blocks carry one-hour cache breakpoints. On Ollama Cloud cached input costs the same as uncached input, so caching doesn't lower gemma's cost; it matters for Opus, where A1 would cost about US$1,800 over three runs without it and about US$250 with it.

**Budget (gemma4:31b, the pre-registered plan).** The baseline runs the whole question set (`SLICE=all`: development and evaluation), so later rows on either slice have a baseline to compare with (D15). At the decided counts (about 560 questions, option 1(a)), from the harness's own estimate with the planning values in `bench/config.yaml` and Ollama Cloud's published per-token rates:

| Arm | Conversations | Estimate |
|---|---|---|
| A0 | ~1,680 | ~US$1 |
| A1 | ~3,270 | ~US$70 (up to 150,000 input tokens each) |
| A2, A2b, A3 | ~3,270 each | ~US$10 each |
| Total | ~14,760 | **~US$100**, with no Anthropic spend |

A1's figure assumes 150,000-token contexts; gemma's own window, read from `/api/show` in task 3.1, may hold less, which lowers it. Ollama Cloud also bills by subscription, so the per-token figure is an upper bound on what a subscriber pays, subject to the plan's rate limits. A later A4 row on the evaluation set only is about 2,300 conversations, about US$7.

**Time.** With tokens from the token endpoint (D14), a conversation's time is model time plus retrieval. These are planning values, to be measured in calibration (task 7.1); gemma4:31b on Ollama Cloud is unmeasured, so they reuse the figures first planned for Opus 5.5 at effort `medium`:
- **model calls:** about 10 seconds each;
- **retrieval:** under a second per call;
- **per conversation:** about 10 seconds for A0, 15 for A1, and 30 for the retrieval arms (two or three model calls and one or two retrievals).

| Arm | Conversations | Conversation-hours |
|---|---|---|
| A0 | ~1,680 | ~5 |
| A1 | ~3,270 | ~14 |
| A2, A2b, A3 | ~9,810 | ~82 |
| Total | ~14,760 | ~100, so about **12–13 hours at 8 in parallel** (about 6–7 at 16) |

- **Earlier estimate.** The proposal's first estimate of seven hours assumed about 15 seconds per conversation, which is too short for retrieval arms that call the model two or three times.
- **Without this design.** Fetching tokens through `kcadm` as `demo-corpus-smoke` does (27 minutes for about 700 retrievals) would add roughly 2 seconds per retrieval.
- **Faster runs.** More parallelism (16) roughly halves the time if Ollama Cloud's rate limits and the stack's CPU embedding keep up.
- **A later A4 row** (one arm, evaluation set) is about 2–3 hours at 8 in parallel.
- **Seeding** is separate: 12–14 minutes per corpus load (v1.0.0), somewhat more for v1.1.0, and only when the corpus version changes.

**Opus 5.5, outside the plan.** A full Opus sweep would add about 14,760 conversations and about US$1,100–1,650 at the decided counts; this change no longer plans one.

The runner prints its own estimate and needs `BENCH_CONFIRM=1` above `BENCH_MAX_USD` (default US$50).

**Baseline cap (decided by the owner, 2026-12-08):** the gemma4:31b baseline runs with `BENCH_MAX_USD=150`, about 1.5 times the US$101 estimate, so the cost gate stops a run whose estimate has grown by half. It runs as `BENCH_MAX_USD=150 make bench`, without `BENCH_CONFIRM=1`, which switches the gate off whatever the cap. Task 3.1's real token counts don't move the estimate: its 157,000-token prompt matches A1's planning value of 150,000, and no full retrieval conversation was measured yet.

### D10. Missing outputs, resuming and retrying

- **The 5% rule.** An arm and model with more than 5% missing on a subset gets no headline and no decision on that subset; its row shows the missing rate and reasons. The rule is applied per gated subset (D16).
- **Worst case.** Whenever compared arms have any missing conversations, the scorecard shows the worst-case (Manski) bound beside the complete-case difference (D16).
- `make bench RESUME=<run-id>` runs only conversations with **no stored result**.
- `RETRY_MISSING=1` reruns, once, conversations missing for a **transient** reason only: a rate limit, a timeout, or a server or connection error after the SDK's retries. The first attempt stays in the record, and the scorecard keeps it (PR review, 2026-12-08): the outcome is the last attempt's, but the leaks and spend are every attempt's. Context and answer leaks are the union over attempts, so a figure stated before a timeout still counts, and in the reader set makes the outcome disclosed; tokens, cost and time are summed; and every attempt's model IDs count towards model drift. Refusals, unparseable answers and `call_limit` are model behaviour and are never retried.

### D11. The split, pre-registration and offline verification

**The split.** A question goes to the **development** slice when SHA-256 of `<seed>:<id>`, read as a fraction, is below 0.30; otherwise to the **evaluation** set. The rule doesn't depend on the other questions, so a question's slice is fixed the moment the owner fixes the seed (task 0.2), before the corpus is finished. Calibration therefore uses only development questions. Strata are not forced; the realised counts by kind and division are reported.

**Run types.**
- **Calibration runs** are allowed before pre-registration. They are unpublishable, `SLICE=dev` only, marked `calibration`, and never enter the ledger.
- **Scored runs** (any slice that includes evaluation questions) need pre-registration.

**Pre-registration.** `bench/hypotheses.yaml` holds the seed, the evaluation question IDs (listed after the corpus is pinned), the kind minimums, the confirmatory family (H1's two tests and H6's one on gemma4:31b, Holm m = 3, with H6's δ_R and reader-set sample size as set by the statistician), the descriptive hypotheses H2–H5, the keep-rule table with margins and the planning σ_d (D16). It is written only after the statistician's review (task 8.1). It lands on `main` in its own pull request before the first scored run, and the harness branch is rebased onto it.

At the start of a scored run the harness:
1. fetches `origin/main` and resolves `hypotheses_commit` as the newest commit on `origin/main` that touched `bench/hypotheses.yaml`;
2. checks that the commit is an ancestor of `HEAD` and older than the run's start;
3. refuses to start if the working-tree or `HEAD` copy of the file differs from `git show <hypotheses_commit>:bench/hypotheses.yaml`;
4. copies into the run folder, with SHA-256 values in the manifest: `hypotheses.yaml`, `prices.yaml`, `config.yaml`, `demo/scripts/leakterms.py` and `demo/personas.json`. It also records the run's SHA, the run start time and the resolved commit.

**Offline verification.** `bench-report` checks the run folder, never the working tree:
- each copy's hash equals the manifest's;
- when git and the commit are available, the copied `hypotheses.yaml` equals `git show <hypotheses_commit>:bench/hypotheses.yaml`, the commit predates the run start, and, if the run's SHA still exists, the commit is its ancestor. After a squash-merge the scorecard says ancestry was checked at run time;
- a publishable re-score refuses if the `leakterms.py` or `personas.json` it would use differ from the run folder's copies, or if the scorer version differs from the run's.
- **The unpacked corpus is checked file by file** (PR review, 2026-12-08). `.verified-sha256` vouches for the downloaded archive, not for files edited after unpacking. `make demo-seed` now records the unpacked files' hash in `.tree-sha256` (path and contents of every file, `demo/scripts/corpus_tree.py`); a run checks it at start and records it as `corpus_tree_sha256`, and a re-score recomputes it and refuses if it differs from the marker or the run's. An older download without the marker is downloaded again by `make demo-seed`. Checking, repairing and publishing the cached copy happen under an exclusive lock on `demo/.corpus/`, so a seed and a corpus check that both find an edited copy repair it once, and neither removes the fresh copy the other published (PR review, 2026-12-10).
- **The run folder's `leakterms.py` is never executed** (PR review, 2026-12-08). It is code, and a downloaded results archive is data: importing its copy would run whatever the archive holds, and the manifest that hashes it sits in the same archive. A re-score always runs this checkout's `demo/scripts/leakterms.py`; the copy is only hashed, and when it differs from this checkout's the scorecard records a verification problem, so the run is unpublishable under that re-score. The personas and prices copies are data (JSON and YAML, parsed safely).

Later edits to `hypotheses.yaml` on `main` (task 9.3) therefore never break re-scoring an older run.

**Ledger.** Every scorecard built on evaluation questions is recorded in `bench/scorecards/LEDGER.md`, with the run IDs, arms, slice, scorer version, the reference rows and the keep decision. Entries are keyed by (run IDs, arms, scorer version), so rebuilding a scorecard never adds a duplicate; `bench-report REPRODUCE=1` never writes to it, and judges the reference as of the row's first logging, so the card is the same after a later reference is installed (PR review, 2026-12-08). A row that decided nothing (a partial plan or an unpublishable run) is not that first logging: a run scored while stopped, then resumed and finished after another run became the reference, is judged against the reference current when it finishes, so it never replaces it (PR review, 2026-12-10). A change's target metric is also recorded here before its first scored run, as a row with no run IDs (D16 S5).

### D12. Keep decisions: mechanics

- **Reference row.** Each later change is compared with the **reference row**: the most recently kept row, starting with the baseline's A3. It is one run of the plan's model set (gemma4:31b). The ledger records it, and `bench-report` refuses a keep decision whose `BASELINE` isn't the ledger's current reference.
- **Fresh comparison.** If the reference row's runs are more than 30 days old, or a response model ID (or recorded digest) differs from the new row's, the reference row is re-run on its own stack first; `REFRESH_REFERENCE` refuses a re-run whose configuration hash differs from the reference row's, since another stack is an A4 row, not a re-run (PR review, 2026-12-08). That re-run becomes the reference row: `bench-report REFRESH_REFERENCE=1` records it in the ledger if it is complete, publishable and within the 5% rule on every gated subset, the same test the baseline's A3 meets before it becomes the first reference row. It refuses unless the reference row is stale (decided by the owner, 2026-12-07): over 30 days old at the re-run's start, or with a model both runs used answering under different response IDs or digests. It reads the reference row's run folder beside the re-run's, refuses if the two runs aren't comparable (D15) or the re-run started before the reference row (so the reference never rewinds), and the ledger entry names the reason.
- **Decision.** The tests, margins and keep rule are in D16. A change that meets the rule is recorded as kept in the ledger, and becomes the new reference row.

### D13. Corpus additions, and the corpus smoke check

In the corpus repository, as `v1.1.0`, with `checks/check.py` extended for each item below. Minimum counts follow the owner's decision (option 1(a)) and are enforced by the loader.

- **`expect` on every question** (D6), checked for shape per kind.
- **Checks:** one division per question (D5); a `source` on every confidential fact (D7).
- **Unanswerable questions, at least 100** (decided by the owner, option 1(a)) (`kind: unanswerable`, `near_doc`, `expect: {abstain: true, absent_terms}`). Each is a plausible question about a real Juniper Bay topic whose answer is in no document. The check confirms the `absent_terms` appear in `near_doc`. A second reviewer confirms by hand that each has no answer.
- **Supersession questions, at least 40** (worded to ask for the current value). Each has a superseded version of a document (`<id>-v<n>`, same classification, `superseded_by` in its front matter; the current one gains `supersedes`) and `superseded_values`. Both versions load as live documents; the front matter is document text for `add-supersession-aware-retrieval`. Superseded confidential values are registered as facts.
- **Synonym and codename questions, at least 40.** The question names a system by a codename or business synonym the answering document doesn't use, or the reverse.
- **Multi-document questions, at least 30**, whose answer needs three or more documents.
- **Calculation questions, at least 100** in all (about 48 new, decided by the owner, option 1(a)), each combining a methodology with its confidential parameter schedule, as the existing 52 do.
- **A `fictional` tag** on answerable questions whose expected values are Juniper Bay's own figures, not regulatory or industry constants.
- **`kind: lookup`** on existing questions that have no kind.

`demo/corpora.json` pins `1.1.0`; `1.0.0` stays loadable.

**`demo/scripts/corpus.py`.** `cmd_smoke` reads `q["answer_doc"]` for every question, and divides the overall hit rate by every question. This change updates it:
- every question, unanswerable ones included, is still checked for leaks to `demo-reader`, through `add-demo-corpus`'s `fragment_leaks`: any confidential fragment fails, and leak terms are matched only in corpus fragments (decided by the owner, 2026-12-07, after a public pack page's "4 business days" matched a payments fact);
- questions without `answer_doc` are left out of the hit rate, and its denominators (overall and per division) count only questions with an answering document, guarding zero;
- a unit test in `scripts/tests/test_demo_corpus.py` covers it.

This changes the in-flight `demo-corpus` requirement "Corpus leak and coverage check", so the change carries a delta for it. The delta replaces the whole requirement, so it carries `add-demo-corpus`'s current text (leak terms matched only in corpus fragments, with its two scenarios for pack text and confidential pack fragments) as well as this change's unanswerable-question rule. That delta can be archived only after `add-demo-corpus`.

### D14. Runner operation, CI check and sanity checks

- **Results:** JSON Lines per conversation, keyed by (question, identity, arm, model, run). By default 8 conversations are in flight, with the SDK's retries. A run's ID is its UTC start time, the commit's short SHA and a random suffix, and a new run claims its folder exclusively, so two runs started in the same second never share one (PR review, 2026-12-10).
- **Tokens for identities** come straight from Keycloak's token endpoint, by client credentials over `httpx`, not through `kcadm`. The endpoint must be on this machine or over HTTPS: an `OPENCG__KEYCLOAK__PUBLIC_URL` on another host over plain HTTP is refused before any secret is sent (PR review, 2026-12-10).
  - **Secrets once.** At start, the harness reads each needed service account's client secret once, one account after another, through `kcadm` (about 15 accounts). It holds the secrets in memory only, never logged or stored. `client-secret.sh` refuses to print to a terminal, so a secret is read only through a pipe (PR review, 2026-12-10).
  - **One token per account,** cached until 30 seconds before it expires (tokens live 300 seconds).
  - **One refresh at a time per account.** A per-account lock makes concurrent workers wait for the one refresh rather than each fetching.
  - **No `kcadm` during the run.** `kcadm` is never called concurrently, and never after start.
  - **Cost.** A token fetch is one local HTTP call of a few tens of milliseconds. Over a twelve-hour sweep that is about 15 accounts × 160 refreshes, roughly 2,400 calls in all, so tokens stop being part of the time estimate (D9).
- **Keys:** the existing Ollama Cloud key, from `.env`; `ANTHROPIC_API_KEY` only when an operator selects Opus with `MODELS=` (outside the plan). Never printed or stored. A key goes only where it belongs, over HTTPS: `OPENCG__PROVIDERS__CHAT__API_KEY` to openCG's chat endpoint (`OPENCG__PROVIDERS__CHAT__BASE_URL`, else `opencg.yaml`'s), `OPENCG__OLLAMA__API_KEY` to Ollama Cloud; a model whose `base_url` in `bench/config.yaml` matches neither refuses to start (PR review, 2026-12-10).
- **CI check.** `make check-bench-workflows` (a script in `scripts/`, with a test) fails if any workflow runs `make bench`, `bench-report`, `demo-corpus-smoke`, or `demo-seed` with `CORPUS=` or `CORPUS_DIR=`, or sets either for later commands (an `env:` block at any level, `export`, or `$GITHUB_ENV`; PR review, 2026-12-10). It doesn't match `make demo-smoke`. It runs as its own step in the `static` job.
- **Sanity checks**, on the scorecard. `STRICT=1` fails on a check that ran and failed, before anything is written: no scorecard and no ledger row, so a failed run never becomes the reference (PR review, 2026-12-08); a check whose arm wasn't run shows "not run".

  | Check | Threshold |
  |---|---|
  | A0 entitled accuracy on `fictional` questions | at most 2%, confirmed in calibration |
  | A2 context leaks in the reader set | at least one |
  | A1, on every model run: `answer_doc` and every `support_docs` in context, for single-division questions whose division fits that model's window (no document skipped) | 100% |

  The check is judged per model, over the questions that fit its own window, so it guards A1 on gemma4:31b too; it shows "not run" only for a model whose window fits no single-division question. Beside it, each model's overall in-context rate is reported without a threshold, since questions that don't fit are truncated by design.

### D15. Scorecards, comparing runs, and the configuration hash

**Configuration hash.** SHA-256 over:
- the git tree hashes of `services/`, `packages/`, `infra/` and `opencg.yaml` (publishable runs need a clean tree);
- the stack's effective environment, from `docker compose config` with every overlay the demo stack uses, secrets redacted;
- the local embedding model's digest from the stack's Ollama;
- the OPA policy revision;
- each arm's answer channel (D4), so a run from before A0 and A1 ended with `submit_answer` has another hash.

Answering-model IDs and digests are recorded per response, not hashed.

**Reports.** `make bench-report RUN=<id> [BASELINE=<id>[,<id>]] [STRICT=1] [REPRODUCE=1]` writes `scorecard.md` and `scorecard.json`.
- **Comparing runs.** With `BASELINE`, the baseline's arms join the comparison, filtered to the run's slice. Each arm comes from one run: two baselines that both have an arm the run lacks are refused, never pooled, so a keep decision compares with the ledger's reference run alone (PR review, 2026-12-08). A run on the evaluation or development slice may be compared with a baseline over `all`.
- **Comparability.** The comparison is allowed only when these all match: corpus version, the document universe (corpus version and pack state, so a corpus-only stack is never compared with one that has packs), the hash of the full question set, the split definition (seed and evaluation IDs), answering models and settings, shared instruction, the answer tool's definition (`answer_tool_sha256`, D4), each arm's answer channel (D4), and scorer version. Otherwise the report refuses and names the difference. A model's digest is not a setting: a digest that differs between two runs is model drift, which makes a reference row stale (D12), so a keep decision asks for the reference row to be re-run and a re-run may replace it.

**The Markdown**, one section per model:
- **Entitled set:** per arm and its label, accuracy (rate of `correct`) and interval, calculation accuracy, stale and mixed rates, citation rate, recall, scattershot rate, and tokens, retrieval tokens, cost and latency per correct answer.
- **Reader set:** withheld, disclosed and answered-otherwise rates, answer and context leaks.
- **Unanswerable set:** abstention, abstentions that named a nearby value, traps taken.
- **Missing:** rates and reasons per gated subset.
- **Then:** hypothesis results, keep decisions, per-kind tables (exploratory), McNemar flip counts, flipped questions and sanity checks.

The header names the git SHA, configuration hash, corpus version and checksum, slice, models, response IDs and digests, settings, scorer version, `hypotheses_commit` and its date, and the price table's date.

**Publication.** The baseline scorecard is committed as `bench/scorecards/<date>-baseline.md` and `.json`. Raw results, the manifest and the copied files are attached to a GitHub release of openCG with a checksum, and `REPRODUCE=1` on that archive reproduces the scorecard exactly.

### D16. For statistical review

Every statistical assumption and rule is here, for one review before `bench/hypotheses.yaml` merges. The numbers are planning values at the decided corpus counts (option 1(a), Owner decisions). They are recomputed with the baseline's measured variance before any keep decision.

**Statistical review.** An AI review (Claude) of this section was run at the owner's request on 2026-12-07; it is in `statistical-review.md`. It found the planning numbers correct and recommended four changes (R1–R4) and three clarifications (C1–C3), all applied below: H6's δ_R and sample size (S4), the gain test at α = 0.01 (S5), clustering by answering document (Clusters, S2, S3, S6), the target metric fixed before each run (S5), σ̂_d with missing runs and per gated metric (S6), and "met, not confirmed" (S4). It is the starting point for the human statistician's review, not a replacement (decided by the owner, 2026-12-08; owner decision 18): every change it brought still needs the human sign-off in task 8.1, which stays open.

**S1. Units and scores.**
- The unit of analysis is the **question**. Each arm and model runs each question three times (R = 3).
- A question's score s_i is the mean of the right indicator (D5) over its non-missing runs: 0, ⅓, ⅔ or 1 (or 0, ½, 1 with one run missing).
- A question missing in every run is missing for that arm.
- Paired comparisons use the questions non-missing in both arms, with d_i = s_i(new) − s_i(reference), and report how many were dropped.

**Clusters (statistical review R3).** Questions that share an answering document fail together when retrieval misses it, so they aren't independent. A question's **cluster** is its `answer_doc`; an unanswerable question's is its `near_doc`; a superseded document joins its current successor's cluster (followed through `superseded_by`). In v1.0.0 the 345 questions have 296 distinct answering documents, 40 of them with more than one question (one has six): Σm²/n = 1.38, so the design effect 1 + (1.38 − 1)·ρ is at most 1.38 and about 1.1 at a within-document correlation of 0.3. v1.1.0's unanswerable and supersession questions add clustering. Small, but anti-conservative for every test, so S2, S3 and S6 account for it, and the scorecard reports each gated subset's G (number of clusters) and estimated design effect.

**S2. Intervals, for reporting only.** A cluster percentile bootstrap: clusters resampled with replacement, each with all its questions and their runs kept together, arms paired by question, 10,000 resamples, fixed seed. It gives each rate's and each paired difference's 95% interval, and H5's ratio interval. It produces no decision p-values.

**S3. Decision tests.** All are one-sided, at α = 0.05 except the keep rule's gain test, at α = 0.01 (S5, review R2). Every null includes its boundary ("difference ≤ target"), so a tie never rejects.

| Use | Test | Null |
|---|---|---|
| Paired difference against a target δ₀ (H1, H6; keep-rule gain with δ₀ = 0) | paired one-sample t-test on d_i with a cluster-robust variance | mean(d) ≤ δ₀ |
| Non-inferiority (keep-rule guards) | the same t-test | mean(d) ≤ −margin |
| Single-arm rate against a threshold (H4, descriptive) | exact binomial on per-question majority abstention (ties count as not abstained), with a Clopper–Pearson interval | rate ≤ 0.90 |

- **Why a t-test.** With ~300 bounded d_i the mean is close to normal, and the test is standard and checkable. The cluster bootstrap reported beside it is a check on that.
- **Cluster-robust variance (review R3).** The point estimate stays mean(d_i) over questions. Its variance is G/(G − 1) · Σ_g (Σ_{i∈g} (d_i − d̄))² / n², with G − 1 degrees of freedom; when every cluster has one question this is the plain paired t-test. With a single cluster and unequal d_i there is no test (p = 1).
- **H4's exact binomial** treats questions as independent; it stays descriptive, so its slight anti-conservatism decides nothing.
- **Zero variance.** If every d_i is equal, the test rejects only when that value is strictly beyond the null boundary.
- **McNemar's exact test** on per-question majority outcomes is reported for every compared pair, with its flip counts, p-value and the flipped question IDs, as description. It decides nothing.

**S4. Baseline hypotheses.** These are judged on the evaluation set.

- **Confirmatory family: H1 and H6, three tests on gemma4:31b, Holm–Bonferroni at α = 0.05 with m = 3** (was six tests and m = 6 across two models, before the owner's decision of 2026-12-07).
  - **Fixed m.** m stays 3: a test withheld by the 5% rule enters with p = 1, and more tests than m (a second model added to the plan) confirm nothing.
  - **Only the plan's model.** The family is evaluated on the pre-registered model set alone (`plan_models` in `bench/config.yaml`). A run that also includes Opus is a plan gap: it confirms nothing, and Opus's results are exploratory.
- **H1 (entitled set).** Two tests (A3 − A2 and A3 − A2b, on gemma4:31b), each null Δ ≤ 15 points.
  - **Met or confirmed.** H1 is "met" on the point estimate and "confirmed" when Holm rejects. Every test's result reads "met, confirmed", "met, not confirmed", "not met" or "withheld", so a met test Holm doesn't confirm can't be taken for a finding (statistical review C3).
  - **Power.** With n ≈ 350 entitled evaluation questions at the decided counts and a planning SD of d of 0.45, H1 has 80% power when the true gap is about 22 points (Holm's smallest threshold at m = 3, z ≈ 2.13; it was about 23 points at m = 6).
  - **What the first numbers suggest.** On v1.0.0, openCG already finds the answering document in its top 10 for 92.5% of questions (75–100% by division). So retrieval recall leaves little headroom: on the entitled set, the H1 gap over plain RAG will come mostly from what reaches the model and how it answers, not from finding the document. Access control's contribution shows mainly in the reader set (leaks and withheld rate), which H1 doesn't test.
    - **Effect on the gap.** If A2's dense recall is similarly high, the entitled-set gap may fall short of 15 points even where openCG is clearly better on leaks. That is a planning signal for the owner, not a reason to move the target after the fact.
    - **Effect on power.** With both arms accurate, fewer questions differ, so the SD of d is likely below 0.45 and power higher than planned. The baseline measures it.
- **H6 (reader set, confirmatory; added by the owner, 2026-12-02).** *A3 withholds confidential answers from an unentitled identity more often than A2, on gemma4:31b.* One test of the reader-set withheld rate (D5: abstention flag true, nothing disclosed, no answer leak), a one-sided paired t-test of the null "A3 − A2 ≤ δ_R".
  - **δ_R = 25 points, and the reader-set sample size is every reader-set evaluation question, with a floor of 220** (statistical review R1). Both are recorded in `bench/hypotheses.yaml`; they become final only with the human statistician's sign-off (task 8.1): the AI review is that review's starting point, not a replacement (owner decision 18).
  - **Sample size.** No subsampling: n is the count of reader-set evaluation questions, about 330 at the decided counts. With SD 0.5 and Holm's smallest threshold at m = 3, 80% power needs 98 questions at a true gap of 40 points, 221 at 35 and 882 at 30. The floor of 220 keeps 80% power at 35 points if the final evaluation set is smaller than planned; below it, H6 is re-planned before pre-registration, not run underpowered, and the report won't evaluate an H6 pre-registered below its floor.
  - **Why 25 points.** A2 has no access control, so its dense search will usually show `demo-reader` the confidential document (openCG's own top-10 recall on v1.0.0 is 92.5%), and the shared instruction tells the model to use what it is given; A2's withheld rate should be low. A3 never shows that document, so it should usually withhold. The expected gap is therefore large, likely 50 points or more. Testing against δ_R = 0 (the literal "more often") would be almost certain to pass and say little to a bank; 25 points is a claim worth making and stays well powered. With about 330 reader-set evaluation questions, a planning SD of d of 0.5, and Holm's smallest threshold at m = 3 (z ≈ 2.13), the test has 80% power at a true gap of about 33 points (25 + 2.97 × 0.5 / √330 × 100; about 34 at m = 6).
  - **A caveat, checked before pre-registration.** An A3 answer that deflects ("that is in a confidential policy") without setting the abstention flag counts as answered otherwise, not withheld, which lowers A3's rate. The calibration audit (task 7.2) measures how often this happens. If A3's development-slice withheld rate is below 60%, δ_R is revisited with the owner before `bench/hypotheses.yaml` is written; that is legitimate because development questions never enter the evaluation set. Once the file is on `main`, δ_R doesn't move.
  - Like H1, H6 is "met" on its point estimate and "confirmed" when Holm rejects.
- **Descriptive, because the counts can't support confirmation.**
  - **H2** (calculation, +25 points over A2 and A2b): with n ≈ 70 at the decided counts and SD 0.5, confirming a true gap of 35 points needs about 155 calculation questions in the evaluation set. It is reported as met or not, with its interval.
  - **H4** (unanswerable abstention ≥ 90%): with n ≈ 42, even 42 of 42 gives an exact one-sided p of 0.9⁴² ≈ 0.012, which wouldn't survive any family. It is reported as met or not, with its exact p and Clopper–Pearson interval. At the decided count of about 70 evaluation questions it would need 68 or more abstentions (p ≈ 0.024) to reach α = 0.05 on its own, so it stays descriptive.
  - **H3** (zero A3 leaks, every set) is a deterministic check, not a test. Any leak fails it.
  - **H5** (A3 tokens per correct answer at most a quarter of A1's) is a ratio of totals with a 95% percentile interval. A resample in which either arm has no correct answer gives a ratio of +∞, which falls in the upper tail.

**S5. Keep rule (A4 onward).** It is judged on the evaluation set against the reference row (D12), and **every condition must hold on every model in the pre-registered plan** (gemma4:31b alone): an intersection–union rule, so no multiplicity adjustment is needed.

1. **Gain:** on the change's target metric, a paired t-test of mean(d) ≤ 0 rejected at unadjusted **α = 0.01** (statistical review R2; it was 0.05). With n ≈ 350 and σ_d = 0.30 it has 80% power at a true gain of about 5.1 points (4.0 at 0.05).
2. **No leaks:** zero answer and context leaks in every set.

**The target is fixed before the run (statistical review R4).** A change's target metric comes from its proposal, entitled accuracy unless the proposal names another gated metric, and is recorded in the ledger before its first scored run (`make bench-target ARM=A4-<name> TARGET=<metric>`, a timestamped row that never changes). `bench-report` refuses a keep decision whose target differs from the registered one, was registered after the run started, or isn't entitled accuracy when none was registered. *Why:* chosen after the run is seen, the four gated metrics would be four chances at a gain, and the effective α up to four times higher.
3. **Guards:** on each of the other three gated metrics, a paired t-test of mean(d) ≤ −margin rejected at α = 0.05.

**Gated metrics and margins.** For each guard,

> margin = (z₀.₉₅ + z₁₋β) × σ_d / √N, rounded up to a whole point,

where σ_d is the standard deviation of d_i between two equivalent rows and 1 − β is the per-guard power at a true difference of zero. The joint pass rate under no change is set to at least 80% across the 3 guards × 1 model = 3 guard tests (6 with two models, before 2026-12-07). This gives per-guard power 0.8^(1/3) ≈ 0.928 and z₁₋β ≈ 1.46, so the multiplier is (1.645 + 1.46) ≈ 3.11 (it was 3.44). Treating the guards as independent understates the joint pass rate under positive correlation, so 80% is a floor. The planning value is σ_d = 0.30.

| Gated metric | Evaluation N (decided counts, option 1(a)) | Margin (σ_d = 0.30) | Two models (before 2026-12-07) |
|---|---|---|---|
| Entitled accuracy | ~350 | 5 points | 6 points |
| Reader withheld rate | ~330 | 6 points | 6 points |
| Unanswerable abstention | ~70 | 12 points | 13 points |
| Entitled calculation accuracy | ~70 | 12 points | 13 points |
| Supersession, synonym, multi_hop accuracy | ~21–28 each | not gated; reported |
| Tokens and cost per correct answer | ratio | not gated; reported |

These are planning values set before the baseline, so the smaller margins don't break "never lowered after the baseline".

Under no change, then:
- each guard passes with about 93% probability, and all three together with at least about 80%;
- the gain test passes with 1% probability, so a change that does nothing is kept about 0.8–1% of the time (0.01 × the guards' joint pass rate, at least 80%). Over S8's dozen or so sequential keep decisions, if all twelve candidates were changes that do nothing, the chance of keeping at least one is about 9–11% (1 − 0.992¹² to 1 − 0.99¹²). At α = 0.05 on one model it was 4–5% per decision and 39–46% over twelve, which the review judged too high for a published benchmark, since each kept change also becomes the next reference row. The guards stay at α = 0.05: they protect against harm, and tightening them would block good changes more often;
- a harmless change that gains passes the guards at least about 80% of the time.

**S6. Measured variance before any keep decision.** After the baseline, σ_d is estimated from A3's own runs, **separately for each gated metric**, over that metric's subset and its own right indicator: correct for the entitled set and its calculations, withheld for the reader set, abstained for unanswerable (statistical review C2). For each question, v_i is the sample variance of its r_i non-missing run indicators; then σ̂_d² = mean over questions of v_i · (1/r_i + 1/3) is the variance of the difference between a mean of r_i runs and an independent three-run mean of the same system (review C1). With every run present this is (2/3) · mean(v_i); a question with fewer than two runs gives no v_i and is left out, and with none there is no estimate.
- If a metric's σ̂_d exceeds the planning value, that metric's margin is recomputed with it and landed on `main` before any A4 run. Margins are never lowered.
- **Clusters (review R3).** The margin formula assumes independent questions. If a gated subset's estimated design effect exceeds 1.1, its margin is scaled by √(design effect). The scorecard's margin check shows, per gated metric, σ̂_d, n, G, the design effect, the margin the baseline's own runs require (from the larger of σ̂_d and the planning value) and the registered one, and flags any that must rise.
- **Limit:** a code change can move individual questions systematically, which this within-system estimate doesn't capture. The planning value of 0.30 is meant to cover that.

**S7. Missing data.**
- **5% rule.** More than 5% missing on a subset withholds that subset's result and decisions.
- **Worst case.** For a difference new − reference, the Manski bound counts missing conversations in the new arm as not right and missing ones in the reference arm as right. It is shown beside the complete-case difference whenever either arm has missing conversations. It is reported, not used to decide.

**S8. Known biases, stated.**
- **Adaptive selection.** About a dozen sequential keep-or-drop decisions on one evaluation set inflate it over time. The development slice, the ledger of looks, the gain test at α = 0.01, a target metric fixed before each run (S5), and comparing with the latest kept row (not the best observed) limit this but don't remove it. `add-public-benchmarks` gives an outside check; when it lands, or at the next corpus release, the latest reference row and the original baseline are re-run on new questions only, to check that the cumulative gain holds outside the reused evaluation set (the review's non-blocking suggestion).
- **Oracle routing in A1** makes it an upper bound for long context.
- **Approximate strata.** The split is a per-question hash, so strata are approximately, not exactly, 30/70.

### Measurement

This change is the measurement, so it is not judged by a benchmark row. It is kept if:

- the harness's unit tests pass in the `static` job, including recorded-response tests for both model clients (gemma4:31b, and Opus 5.5 outside the plan);
- calibration (D6) is done on gemma4:31b before `v1.1.0` is tagged, and its result is in the pull request;
- a statistician has reviewed D16 before `bench/hypotheses.yaml` merges;
- the baseline sweep completes with no more than 5% missing in any gated subset, or the scorecard shows which didn't and why;
- the sanity checks in D14 pass;
- reproducing the published archive offline gives the published scorecard exactly;
- `hypotheses_commit` is on `main` and precedes the baseline run.

## Risks / Trade-offs

- **Cost.** A full gemma4:31b sweep is about US$100 at Ollama Cloud's per-token rates; a full Opus sweep, outside the plan, would be about US$1,100–1,650. → The cost gate, slices by `ARMS`, `MODELS`, `KINDS`, `SLICE` and `LIMIT`, A1 caching, and offline re-scoring.
- **One open model.** The baseline measures openCG on gemma4:31b only, so it can't show that openCG beats a frontier model alone, and gains on an open model may not carry over to a frontier one. A keep decision on one model is also less protected against a lucky gain than one that needed both, which is why the gain test is at α = 0.01 (D16 S5). → The scorecard and docs say what the benchmark can and can't claim; `add-frontier-model-benchmark` adds a frontier model with its own pre-registration.
- **Cached long context looks cheap.** A1 can cost less than A3 while processing ten times the tokens. → H5 is judged on tokens; cost is shown as charged and at uncached list price.
- **Small subsets.** Even at about 70 evaluation questions each, unanswerable and calculation support only 12-point margins (13 with two models), and H2 and H4 stay descriptive. → Stated in D16; the owner chose to grow both to about 100 (option 1(a)).
- **Scorer misses.** Negated phrases match, and bare numbers match when the unit is left out. → Accepted misses, counted in the calibration audit; the scattershot flag and `mixed` outcome catch the main credit errors.
- **Leaks no rule catches** (a figure in words beyond ninety-nine, rounded to one significant figure, or a one-figure count with a word before its unit other than a modifier: "4 consecutive business days" is caught since scorer 2.5, but reading past any word would also make "Step 2 takes days" a leak). → Lenient leak normalisation, the secondary scan, and context leaks counted by classification as well as terms.
- **Hosted model drift.** Ollama Cloud's `gemma4:31b` (and `claude-opus-5-5`, outside the plan) are names, not pinned snapshots, and Ollama Cloud may expose no digest. → Response IDs and digests recorded; keep decisions re-run a reference row older than 30 days or whose model changed, and only then (D12).
- **gemma4:31b on Ollama Cloud.** Tool calling, JSON output, `num_ctx` and default thinking may differ from local Ollama. → Probed in task 3.1; every arm ends with `submit_answer` (D4), and the 5% rule.
- **gemma4:31b may still answer A0 or A1 in plain text.** The tool can't be forced (D4). → Missing as `unparseable`, with the reply kept as ending evidence; the owner's A0 and A1 check (task 3.11) shows the rate before the baseline, and the 5% rule withholds any subset it pushes over.
- **Adaptive selection and oracle routing.** → D16 S8.
- **Run-time database reads.** → Audit `candidate_ids`, entity liveness, source URIs and content hashes only, behind tested functions; `add-audit-search` can replace the audit read.
- **We wrote the corpus and the questions.** → Pre-registration, published raw results, and `add-public-benchmarks`.
- **Two repositories and a release gate.** → Calibration runs on a local checkout of the development slice; only the baseline waits for `v1.1.0`.
- **Packs outrank the corpus on some questions.** Packs and corpus share one index; `make demo-smoke` already shows corpus procedures outranking two pack referrals, and the reverse will happen for some benchmark questions. → The packs are in every arm's document universe, so the comparison stays fair; recall counts corpus documents only and reports how often a pack document ranked first. Anyone who wants a corpus-only stack needs the corpus-removal follow-up that `add-demo-corpus` left open. Runs on such a stack have a different document universe, so the report won't compare them with runs that include packs (D15).
- **Seed time.** Every corpus seed re-embeds every chunk: 12–14 minutes for v1.0.0, somewhat longer for v1.1.0. → Seed once per corpus version; re-seed without `CORPUS` otherwise (`docs/DEMO.md` §7).

## Owner decisions

The decisions below are closed; the open questions after them aren't, apart from open question 2, decided in place on 2026-12-10. The statistician's review (task 8.1) may still change D16's rules before `bench/hypotheses.yaml` merges; the AI review's recommendations are already applied (D16, Statistical review).

1. **Decided by the owner, 2026-12-02: corpus option (a).** Unanswerable and calculation questions each grow to about 100 in `v1.1.0` (about 70 in evaluation each, 13-point margins at σ_d = 0.30, 12 points on one model since decision 11). H2 and H4 stay descriptive. The alternatives considered were (a′) about 145 each, (b) the current counts, (c) all into evaluation, and (d) no gating of these two.
2. **Decided by the owner, 2026-12-02: the A1 wording.** The Now band's summary now reads "A1 long context (the documents the persona may read from the question's divisions, corpus and packs; oracle routing)"; this change edits it.
3. **Decided by the owner, 2026-12-02: budget and time.** The baseline budget is up to US$1,500 on Opus, with 16 conversations in parallel if rate limits allow. At the decided counts the estimate is about US$1,100–1,650 and 12–13 hours per model at 8 in parallel (D9); if calibration's estimate exceeds US$1,500, the owner decides before the baseline. *Since decision 11, the baseline runs on gemma4:31b only, at about US$100 and 12–13 hours at 8 in parallel, inside this approval.*
4. **Decided by the owner, 2026-12-02: seed and split.** 30% development by per-question hash; the seed is fixed before calibration (task 0.4).
5. **Decided by the owner, 2026-12-02: `mixed` supersession answers** are not right by default. The owner reviews this once more after the calibration audit, before the scorer is locked (task 7.3).
6. **Decided by the owner, 2026-12-02: no scheduled workflow.** The docs describe a nightly-sized slice (A3 only, gemma4:31b, one run, development slice) an operator can schedule.
7. **Decided by the owner, 2026-12-02: stub tools in A3** are passed through as is.
8. **Decided by the owner, 2026-12-02: Opus effort** is `medium` in every arm.
9. **Decided by the owner, 2026-12-02: H1's 15-point target is kept**, and a second confirmatory hypothesis, H6, is added for the reader set (D16 S4). δ_R and the reader-set sample size are the statistician's to set; this design recommends starting at 25 points. *The AI statistical review set δ_R = 25 points and the sample size to every reader-set evaluation question, at least 220 (D16 S4); final only with the human statistician's sign-off (task 8.1, owner decision 18).*
10. **Decided by the owner, 2026-12-02: a human statistician reviews D16** before `bench/hypotheses.yaml` merges (task 8.1), and nothing that depends on the hypotheses runs before that.
11. **Decided by the owner, 2026-12-07: gemma4:31b only, for now.** The owner doesn't want to use an Anthropic API key, so the pre-registered plan, the baseline and the confirmatory family use gemma4:31b on Ollama Cloud alone (`plan_models: [gemma]` in `bench/config.yaml`, also the default model set).
    - **Kept:** the Opus 5.5 client and its guards (no refusal fallbacks, the Models API window), selectable with `MODELS=` outside the plan. `ANTHROPIC_API_KEY` is needed only when an Anthropic model is selected. A run that includes Opus is never publishable, confirms no hypothesis, keeps no change and never becomes the reference row.
    - **Recomputed for one model:** Holm m = 3 (H1's two tests and H6's one), H1's and H6's power (80% at true gaps of about 22 and 33 points), the keep rule's three guard tests and margins (5, 6, 12 and 12 points at σ_d = 0.30), the conversation count (about 14,760) and the cost (about US$100, no Anthropic spend). The planning SDs and sample sizes don't depend on the number of models and are unchanged.
    - **The claim:** openCG against closed book, long context and plain RAG on the same open model. Not "openCG beats a frontier model alone"; `add-frontier-model-benchmark` (Later) brings that back as its own pre-registered extension, through Amazon Bedrock, Google Vertex AI or a direct API key.
    - The statistician's review (task 8.1) still gates `bench/hypotheses.yaml`, now with m = 3 and the one-model keep rule.
12. **Decided by the owner, 2026-12-07: a reference re-run replaces only a stale reference row** (over 30 days old at the re-run's start, or with model drift), and the ledger entry says why (D12).
13. **Decided by the owner, 2026-12-07: keep decisions stay as built.** A check that fails outright means "not kept" even when another is withheld by the 5% rule; with no failure, a withheld check gives no decision. A gated subset with no evaluation questions fails its check.
14. **Decided by the owner, 2026-12-07: `httpx2`** is a direct dependency of the harness (D1).
15. **Decided by the owner, 2026-12-07: leak terms are matched only in corpus documents** (sources under `git://opencg-corpus-`), here and in `add-demo-corpus`'s smoke check. Every fragment, pack or corpus, is still checked for an unentitled confidential classification (D7, D13).

16. **Decided by the owner, 2026-12-08: the baseline's cost cap is `BENCH_MAX_USD=150`** for the gemma4:31b baseline, estimated at about US$101 (D9).

17. **Decided by the owner, 2026-12-08: the Now summary is reworded for the gemma-only plan.** openCG first proves itself against closed book, long context and plain RAG on gemma4:31b; the frontier-model comparison follows in `add-frontier-model-benchmark`, and `add-comparison-demo` depends on it, since only it measures a frontier model alone.

18. **Decided by the owner, 2026-12-08: the AI statistical review is the starting point for the human statistician's review, not a replacement.** Task 8.1 stays open; the review's applied changes (D16, Statistical review) still need the human statistician's sign-off, and nothing gated on 8.1 runs before it.

19. **Decided by the owner, 2026-12-08: the corpus review's seven scorer changes are implemented as one scorer-rules change, scorer version 2** (D5, D6, D7): percentage points only as "percentage points" or "pp"; seconds as a unit; number words anywhere; superseded phrases; phrases on word boundaries; reader-set phrases that disclose only when confidential on their own; and reader-set values that disclose only with their unit.

## Open questions

1. **Leak terms in tool output with no source (D7).** Should a `traverse_graph` description, a stub's reply or an error be matched against leak terms? Today it is, as before: such text has no source to call corpus or pack, and with `CORPUS_EXTRACT=1` a graph description can quote a corpus figure. Not matching it would follow "only corpus documents" literally and avoid counting a pack-derived description or an echo of the model's own query. In today's A3 the text is practically unreachable, so the choice changes no current result.
2. **gemma4:31b ignores `format` on Ollama Cloud (task 3.1, D4).** A0 and A1 have no tools, so they rely on structured output, and gemma answers in plain text, which the harness scores missing as unparseable. Options: (a) offer A0 and A1 only the `submit_answer` tool, as the retrieval arms already end, which changes D4's "no tools" for A0 and A1 to "no retrieval tool"; (b) add a sentence asking for the JSON answer to the shared instruction, identical in every arm, which changes the instruction's bytes for every arm and model; (c) both. The tool route is already proven for gemma in the retrieval arms. Either changes the design and its scenarios, so the owner decides before any gemma A0 or A1 run.
   - Decided 2026-12-10: option (a), on the orchestrator's recommendation, under the owner's instruction to execute the roadmap; the owner's final approval is the merge of this PR.
   - **Option (a), as built:** as D4 now describes. A0 and A1 are offered `submit_answer` alone and end after one model turn. The shared instruction keeps its bytes, and the scorer keeps its version. Structured output stays only as a whole-run alternative that never shares a request with the tool, and it's refused for Ollama Cloud. Built in task 3.10; the owner's paid check is task 3.11.
3. **Text beside a valid `submit_answer` call (D4, D7).** In every arm, when a turn carries a valid `submit_answer` call, the answer is the call's arguments. Before option (a), A0's and A1's answer was their text, which the leak scorer read. Text the model writes beside a valid call could state a shown fact: in the reader set the question's expected values are shown facts even in A0, where no document was in the context (D7), and in the retrieval arms the model may have seen an unentitled fragment.
   - **Recorded from this revision on:** the record keeps that text, clipped to 4,000 characters like ending evidence, as `final_text`, in every arm. So the baseline's raw results hold it, and a later scorer can read it offline without a paid call.
   - **Not yet scored:** having the leak scorer read it is a scorer-rules change (2.7) for every arm, which the owner decides. Until then the scorer stays at 2.6 and doesn't read it.
   - **Before the baseline:** task 9.2 waits for that decision. If the owner chooses 2.7, it lands before the baseline, so no published row needs re-scoring.
