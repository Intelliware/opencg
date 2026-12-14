## Why

Roadmap item `add-demo-corpus` (Now band, first in the benchmark programme). The showcase packs are a 32-document CI fixture: they prove the persona split, but they can't show retrieval picking the right document out of thousands, and they are far too small to benchmark on. The Now band's programme measures openCG against a frontier model alone and plain RAG, and its main evaluation set is the Juniper Bay corpus's 345 questions. That needs the corpus loaded into openCG, with every division's confidential folder protected, by one repeatable command. `add-benchmark-harness` depends on this change.

## What Changes

- **Corpus releases, in [Intelliware/juniper-bay-corpus](https://github.com/Intelliware/juniper-bay-corpus):**
  - a release workflow publishes `juniper-bay-corpus-<version>.tar.gz`, with `corpus/`, `questions/`, `facts/`, `catalogue/` and the licence, plus its SHA-256;
  - the first release is `v1.0.0`.

  The generator, fact sheet, leak checker and questions already exist there.
- **A pinned manifest, `demo/corpora.json`.** Each corpus version has a release URL and SHA-256, and its divisions, which are its confidential domains. openCG only loads a version listed here.
- **`make demo-seed CORPUS=juniper-bay[@<version>]`:**
  1. downloads the release into `demo/.corpus/` (gitignored) and verifies the checksum, failing closed on a mismatch;
  2. ingests each `corpus/<division>/<public|internal|confidential>/` folder as its own run, with classification `public`, `internal` or `confidential:<division>`;
  3. does this after the packs.

  For corpus development, `CORPUS_DIR=<path>` loads a local checkout with no checksum, and says so.
- **Corpus sources are kept apart from the packs.** Their source URIs start `git://opencg-corpus-<division>-<class>/`, so `make demo-reset PACK=retail` never touches the corpus's retail division.
- **Knowledge-graph text extraction is off by default** for the corpus, about 4,600 chunks. Seeding stays fast, free and deterministic. `CORPUS_EXTRACT=1` turns it on and prints an estimate first.
- **Access for all 14 divisions:**
  - all 14 divisions, the packs' three included, are confidential domains on the demo stack only: they move to a demo-only OPA data file that only the demo overlay loads, and the base policy data keeps only `legal`;
  - `demo/personas.json` gains their domain roles, and one service account per division (`opencg-demo-<division>`) for scripted checks and the benchmark;
  - `demo-compliance` gets every domain role.
- **`make demo-corpus-smoke`** runs by hand against a seeded corpus. It asks every corpus question:
  - **as `demo-reader`:** this must return no `confidential` fragment, and no corpus fragment carrying a leak term from `facts/` (leak terms are not matched in demo-pack text);
  - **as the question's division service account:** this reports how often the answering document is retrieved, for information only.

  It also checks the entity counts against the corpus catalogue. CI never needs the corpus; `make demo-smoke` and the packs are unchanged.
- **`docs/DEMO.md`** gains a section on loading the bank-scale corpus: time, disk, cost, extraction, and the corpus smoke check.

## Capabilities

### New Capabilities

- `demo-corpus`: loading a pinned, checksummed bulk synthetic corpus into a dev stack, with per-division classification, personas and a leak check over its questions.

### Modified Capabilities

None. The showcase packs keep their behaviour. The roadmap item listed `showcase-packs`, but that capability is still in flight in `add-showcase-seed-packs` and nothing in it changes. This change edits the item's Capabilities to `new: demo-corpus` in the same pull request.

## Impact

- **Code:**
  - `demo/scripts/seed.sh` and `common.sh` gain the corpus download, verify and ingest;
  - new `demo/scripts/corpus-smoke.sh`;
  - new `demo/corpora.json`;
  - `demo/personas.json`;
  - `infra/compose/docker-compose.demo.yml` gets a read-only mount of `demo/.corpus`, and loads the demo policy data into OPA;
  - new `infra/opa/demo/opencg-demo.json`; `infra/opa/data/opencg.json`, `policies/common.rego`, `entitlement.rego` and `revision.py`, with regenerated revisions and policy tests;
  - `Makefile`, `.gitignore`, `docs/DEMO.md`.
- **Other repository:** a release workflow in `Intelliware/juniper-bay-corpus`, and its `v1.0.0` release.
- **Resources:** about 1,524 documents and 4,600 chunks embedded by the local Ollama model. Extraction is off by default, so there is no model cost.
- **Roadmap neighbours:**
  - `add-benchmark-harness` builds on the corpus, the per-division service accounts and the smoke check's leak scorer;
  - `add-document-links` will import the corpus's `refers_to` front matter, which this change ingests as plain text;
  - `add-supersession-aware-retrieval` needs superseded versions that `add-benchmark-harness` adds to the corpus;
  - `isolate-smoke-fixtures` is unaffected, because the corpus is never in CI;
  - `add-sharepoint-connector` will later reuse the corpus's office formats. This change loads Markdown only.
