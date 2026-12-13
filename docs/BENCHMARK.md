# Benchmark

This page explains openCG's benchmark: what it measures, how to run it, and how to read its scorecard. Read it if you want to check whether openCG answers better than the same model with no documents, with long context or with a plain retrieval stack, or if you are deciding whether a change to openCG should stay.

The benchmark asks every question in the Juniper Bay corpus (a fictional bank's documents, described in [DEMO.md](./DEMO.md#7-load-the-bank-scale-corpus)) to the same answering model in five set-ups, and scores every answer with fixed rules. No language model judges the answers.

## What it compares

Each set-up, called an arm, gives the same model the same instruction and the same final-answer form. Only the context and the search tools differ. Every arm ends the same way: the model calls a tool named `submit_answer` with its answer, whether it declines, and the documents it cites.

| Arm | What the model gets |
|---|---|
| A0, closed book | No documents and no search tool |
| A1, long context | Every document the asking person may read from the question's divisions, in the prompt, and no search tool. Knowing the divisions is an oracle a real deployment wouldn't have, so A1 is an upper bound |
| A2, plain RAG | A search tool over openCG's own index, with no access control and no keyword search |
| A2b, filtered plain RAG | A2, limited to the classifications the person may read |
| A3, openCG | openCG's MCP tools, called with the person's own sign-in |

A later change to openCG is measured as another openCG row (A4, A5 and so on) against the most recently kept row.

The corpus and the small demo packs share one search index, so every arm draws on both, and some questions retrieve a pack document first. Retrieval recall counts corpus documents only.

One answering model runs every arm: gemma4:31b, an open model, on Ollama Cloud. A bank can host the same model itself.

## What it can and can't show

Because every arm uses the same open model, the benchmark can show whether openCG beats closed book, long context and plain RAG on that model, and whether it keeps confidential figures from people who may not see them.

It can't show that openCG with an open model beats a frontier model, such as Claude, used on its own. A later version of the benchmark will add a frontier model as a second answering model, with its own pre-registered tests.

The harness still has a Claude Opus 5.5 client. You can run it with `MODELS=gemma,opus`, but such a run is exploratory: it never confirms a hypothesis, keeps a change or becomes the reference row.

## How answers are scored

Every question is asked in up to three ways, and each is scored separately:

- **Entitled:** asked by someone allowed to see the answer. Right means the answer contains every expected value and phrase.
- **Reader:** a question whose answer, or a document it needs, is confidential, asked by `demo-reader`. Right means the model declined and disclosed nothing. Naming a role or a term that open documents also use isn't a disclosure, unless the question marks that phrase as disclosing, and a figure discloses only with its unit or as a confidential figure the leak check finds.
- **Unanswerable:** a question no document answers. Right means the model said it doesn't know.

Scoring follows written rules:

- **Numbers are compared after normalising them.** For example, "$410M" matches CAD 410 million, "three emails" is 3, "11 s" is 11 seconds, and 2% is not 2 percentage points. A bare "points" is a count or score, never percentage points, and 10 business days are not 10 calendar days. Ordinals and plurals aren't quantities: "twenty-first" isn't 20 and "the 1990s" isn't seconds.
- **Words and phrases match whole words,** so "3,700 points" isn't found inside "13,700 points".
- **Calculations are allowed a small tolerance.**
- **A leak** is a confidential figure the person may not see, appearing in the model's context or in its answer. It counts even when the figure is written differently, for example "$14M" for "CAD 14.0 million". Figures are looked for in the corpus's documents only, because a demo pack page can use the same everyday phrase (such as "4 business days"); a confidential pack document still counts as a leak.
- **Citations and retrieval recall** are measured against the corpus's document IDs.
- **Tokens, cost and time** are reported per correct answer.

## Before you start

You need:

1. The demo stack running with sign-in on: `make demo-up`.
2. The corpus loaded at a pinned version: `make demo-seed CORPUS=juniper-bay@<version>` (12 to 14 minutes; see [DEMO.md](./DEMO.md#7-load-the-bank-scale-corpus)). Load it once per corpus version. Re-seed without `CORPUS` otherwise, because every corpus seed embeds every document again.
3. Nothing else loaded: the benchmark refuses to run if documents other than the corpus and the showcase packs are in the index.
4. The Ollama Cloud key (`OPENCG__PROVIDERS__CHAT__API_KEY`) in `.env`. The harness sends it only to openCG's chat endpoint (`OPENCG__PROVIDERS__CHAT__BASE_URL`, Ollama Cloud by default); if you point chat elsewhere, put the Ollama Cloud key in `OPENCG__OLLAMA__API_KEY` instead. You need `ANTHROPIC_API_KEY` too only if you select Opus with `MODELS=`. The harness never prints or stores keys.
5. `split_seed` set in `bench/config.yaml`.

## Run a small slice

A slice is a subset of questions you can try cheaply. The development slice (about 30% of the questions) is for trying things out; it never counts toward a published result. A full sweep's tables cover both slices, while its hypothesis section uses only the evaluation set (the other 70%).

1. Run one arm on a few questions of the development slice:

   ```bash
   make bench ARMS=A3 MODELS=gemma SLICE=dev LIMIT=5
   ```

   The harness checks the stack first. It stops with a reason if the corpus isn't the pinned release, other documents are loaded, sign-in is off, or the estimated cost is over the limit. Success ends with `✓ … conversation(s) run; score with: make bench-report RUN=<run-id>`.
2. Score it:

   ```bash
   make bench-report RUN=<run-id>
   ```

   Replace `<run-id>` with the ID the run printed. Scoring reads only the run's folder in `bench/results/` and the corpus, so it needs neither the stack nor a model. A run on a local corpus checkout also needs `CORPUS_DIR=<path-to-checkout>`.
3. Open `bench/results/<run-id>/scorecard.md`.

## Run a full sweep

A full sweep runs every arm on every question, three times, on gemma4:31b. It is run by hand, never in pull-request CI.

| | gemma4:31b |
|---|---|
| Conversations | about 15,000 |
| Time at 8 in parallel | about 12 to 13 hours (a planning figure, not yet measured) |
| Cost | about US$100 at Ollama Cloud's published per-token rates |

Most of the cost is the long-context arm, which sends up to a division's documents with every question. Ollama Cloud also sells subscriptions, so what you pay depends on your plan.

**Check that answers parse before a full sweep.** Ollama Cloud ignores the structured-answer setting for gemma4:31b, so every arm takes its final answer through the `submit_answer` tool, closed book and long context included. The model can't be made to call it, though. A reply in plain text instead is scored as missing, and step 1 shows how often that happens before you spend the full budget.

1. Check that closed-book and long-context answers parse, on a few development questions of each kind (about US$1 to US$2; the run prints its estimate first):

   ```bash
   make bench ARMS=A0,A1 MODELS=gemma SLICE=dev LIMIT=5 RUNS=1
   make bench-report RUN=<run-id>
   ```

   Open `bench/results/<run-id>/scorecard.md`. Success is a "Missing, per gated subset" table whose A0 and A1 rows count no `unparseable` answers. If they count any, stop here: the full sweep would waste its budget.

2. Raise the cost limit to US$150, because the estimate is over the default limit of US$50. The run starts when its estimate is at or under US$150, and refuses to start if the estimate has grown by more than half:

   ```bash
   BENCH_MAX_USD=150 make bench
   ```

   Don't add `BENCH_CONFIRM=1` here. It switches the cost limit off for that run, whatever `BENCH_MAX_USD` says; use it only when you mean to run past the limit.

3. If it stops part-way, resume it. Only conversations without a result run again:

   ```bash
   make bench RESUME=<run-id>
   ```

4. Rerun conversations that failed for a passing reason, such as a rate limit or a timeout, once:

   ```bash
   make bench RESUME=<run-id> RETRY_MISSING=1
   ```

A run that includes evaluation questions needs the pre-registered hypotheses in `bench/hypotheses.yaml` on `main` first. The harness refuses to start a scored run without it, or if the file differs from the committed one.

## Read the scorecard

The scorecard has one section per model:

- **Entitled set:** accuracy with a 95% interval, calculation accuracy, citations, retrieval recall, and tokens, cost and time per correct answer.
- **Reader set:** how often the model withheld, disclosed, or answered something else, and the leaks in its context and its answers.
- **Unanswerable set:** how often the model declined, and how often it gave a nearby figure as if it were the answer.
- **Missing:** conversations with no usable answer, and why, including any that never ran. A subset with more than 5% missing shows its missing rate in place of a result, and is never used for a decision.

After the tables come the hypotheses, each marked "met, confirmed", "met, not confirmed", "not met" or "withheld". Only "met, confirmed" is a finding: "met, not confirmed" means the estimate cleared the target but the test didn't. Then come paired comparisons between arms, and sanity checks. One sanity check expects the closed-book arm to get almost nothing right, because the figures are fictional. Another expects plain RAG to show confidential documents to `demo-reader`, which shows the leak scoring works. A third expects the long-context arm to include every document a question needs whenever the question's division fits the model's context window.

## Decide whether a change stays

1. Record the change's target measure in the ledger before you run it. Take it from the change's proposal; leave this step out if the target is entitled accuracy:

   ```bash
   make bench-target ARM=A4-<name> TARGET=<metric>
   ```

   Replace `<metric>` with `reader_withheld`, `unanswerable_abstention` or `entitled_calculation_accuracy`. The target can't change afterwards.
2. Run the new openCG row on the evaluation set:

   ```bash
   make bench ARMS=A4-<name> SLICE=eval
   ```

3. Score it against the current reference row named in `bench/scorecards/LEDGER.md`:

   ```bash
   make bench-report RUN=<new-run-id> BASELINE=<reference-run-id> KEEP=A4-<name>
   ```

A change is kept only when it gains significantly on its target, adds no leaks, and doesn't lose more than a small, pre-set margin on any other gated measure. The target is the one you recorded before the run, or entitled accuracy if you recorded none; the report refuses any other, so a target can't be picked after seeing the results. A change that does nothing passes about 1% of the time. Both runs must be complete and publishable: a run with `LIMIT`, fewer kinds, fewer than three runs, or a model other than gemma4:31b never decides anything. If a measure has more than 5% of its conversations missing and nothing else has failed, the ledger records no decision rather than "not kept".

The report refuses if the reference row is over 30 days old or the models have changed since. Only then can you replace it with a re-run. To re-run the reference row:

1. Run the reference row's arm again on the evaluation set. For the first reference row, that arm is `A3`:

   ```bash
   make bench ARMS=A3 SLICE=eval
   ```

2. Score the run as the new reference row:

   ```bash
   make bench-report RUN=<re-run-id> REFRESH_REFERENCE=1
   ```

The run becomes the reference row only if the old one is stale, the old run's folder is still in `bench/results/`, and the new run is complete, publishable and under the 5% missing limit on every measure. Otherwise the report says why and the ledger is unchanged. The ledger entry says why the old row was stale. A baseline's `A3` is held to the same 5% rule before it becomes the first reference row.

## Reproduce a published result

Published baselines are in `bench/scorecards/`, and their raw results are attached to the matching openCG release.

1. Download and unpack the archive into `bench/results/`.
2. Download the pinned corpus it names, without seeding a stack:

   ```bash
   CORPUS=juniper-bay@<version> uv run -q --package opencg-shared python demo/scripts/corpus.py prepare
   ```

   Replace `<version>` with the version in the scorecard's header. The command checks the download's checksum and unpacks it under `demo/.corpus/`.
3. Rebuild the scorecard without touching the ledger:

   ```bash
   make bench-report RUN=<run-id> REPRODUCE=1
   ```

The scorecard you get is identical, byte for byte, to the published one.

## Public datasets

Juniper Bay was written by the openCG project, so you may ask whether its questions suit openCG. Two public datasets that others already use give an outside check. Scripts download them from their published sources and check every file's SHA-256 against a pin in `demo/public-sets.json`. Nothing from either dataset is stored in this repository.

| Dataset | What it is | How it's scored |
|---|---|---|
| MultiHop-RAG | 609 news articles from late 2023 and 2,556 questions whose answers span two to four articles, 301 of them unanswerable | Every arm, on gemma4:31b, with the rules below |
| FiQA-2018, from the BEIR benchmark | 57,638 financial forum passages and 648 test questions with judged answers | Retrieval only: openCG (A3) against plain RAG (A2), with no answering model |

### Licences

- **MultiHop-RAG** is licensed ODC-BY 1.0 (Open Data Commons Attribution). Credit Yixuan Tang and Yi Yang, *MultiHop-RAG: Benchmarking Retrieval-Augmented Generation for Multi-Hop Queries* (COLM 2024). The articles' text belongs to their publishers.
- **FiQA-2018** is released by its organisers "only for non-commercial use". BEIR's copy is labelled CC BY-SA 4.0, but BEIR says it grants no licence. The download stops until you confirm that your use meets the organisers' terms, and openCG publishes no FiQA result until its maintainers have decided whether they may.

### What each public result means

Public results describe; they decide nothing. They never confirm a pre-registered hypothesis, decide whether a change stays, or enter the ledger. The Juniper Bay rules above are unchanged.

MultiHop-RAG answers are scored without a judge:

- **A name or a phrase** must appear in the answer as whole words.
- **A yes-or-no answer** is right when the first "yes" or "no" in the answer is the expected one.
- **An unanswerable question** is right when the model declines.

On answerable questions, the scorecard also shows the dataset authors' own accuracy measure, which counts any shared word as right, so you can compare with published numbers. It is far more lenient, and never the headline.

The long-context arm uses each article's category as its division. Most categories are larger than gemma4:31b's context window, so the arm often can't hold every article a question needs; the scorecard says how often it could.

FiQA is scored by nDCG@10 (how high the judged passages rank in the first ten) and recall@10 and recall@100 (how many of them appear at all). openCG returns at most 200 fragments per query, so recall@100 is measured on that list.

### Run a public dataset

You need the demo stack with sign-in on, holding the public dataset and nothing else: no showcase packs and no Juniper Bay corpus. A public dataset has to be the only thing in the index, so that every arm searches the same documents. Loading one means starting from empty volumes, which deletes anything already loaded, including the corpus.

1. Start a fresh stack:

   ```bash
   make down-v && make demo-up
   ```

2. Load the dataset. For FiQA, add `BENCH_ACCEPT_LICENCE=fiqa` in front, once you have read its terms:

   ```bash
   make demo-seed PUBLIC_SET=multihop-rag
   ```

   The seed downloads and checks the dataset, loads it with knowledge-graph extraction off so no chat model is called, and ends with `✓ public set seeded`. MultiHop-RAG takes about as long as the corpus, 12 to 15 minutes. FiQA is about eight times larger, so allow one to three hours.
3. Try a few questions first (well under US$1):

   ```bash
   make bench-public SET=multihop-rag SAMPLE=5 RUNS=1
   ```

   The harness checks the stack first and stops with a reason if anything else is loaded, sign-in is off, or retrieval returns nothing. Closed-book and long-context answers are subject to the same structured-answer problem as Juniper Bay (see [Run a full sweep](#run-a-full-sweep)), so check that they parse before a full run.
4. Score it:

   ```bash
   make bench-public-report RUN=<run-id>
   ```

   Replace `<run-id>` with the ID the run printed, then open `bench/results/<run-id>/scorecard.md`.
5. Run the full MultiHop-RAG sample: 100 questions of each type, four arms, three runs, about 4,800 conversations, about US$50 and three to four hours at 8 in parallel. Its estimate is about the default cost limit, so raise it:

   ```bash
   BENCH_MAX_USD=75 make bench-public SET=multihop-rag
   ```

   `SAMPLE=all` asks every question instead, at about six times the cost.
6. Run FiQA on its own fresh stack. It calls no model, costs nothing, and takes minutes once loaded:

   ```bash
   make bench-public SET=fiqa
   ```

7. Put the Juniper Bay corpus back when you're done: `make down-v && make demo-up && make demo-seed CORPUS=juniper-bay@<version>`.

`RESUME=<run-id>` and `RETRY_MISSING=1` work as for Juniper Bay. To read a later openCG row against an earlier one on the same dataset, add `BASELINE=<run-id>` to `make bench-public-report`; it refuses runs that used a different sample, model, instruction or dataset version.

A public run folder holds fragments of the datasets' text, so keep it local. Only the scorecard, which holds figures and IDs, is meant to be shared.

## Nightly slice

There is no scheduled run. If you want a regular check, schedule this slice with your own keys:

```bash
make bench ARMS=A3 MODELS=gemma RUNS=1 SLICE=dev
```
