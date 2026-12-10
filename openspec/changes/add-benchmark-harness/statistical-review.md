# Statistical review of `add-benchmark-harness` design D16

- **Reviewed:** `openspec/changes/add-benchmark-harness/design.md` D16, with D5, D10, D11 and D12, at commit `7f3fcda` (PR #16).
- **Date:** 2026-12-07.
- **Reviewer:** an AI review (Claude), run at the owner's request. The design's task 8.1 and owner decision 10 ask for a **human** statistician. This review doesn't tick 8.1 by itself: the owner either accepts it in place of the human review, or hands it to the human reviewer as a starting point.

## Verdict

D16 is sound and can go ahead with four changes. The units, tests, multiplicity handling, missing-data rules and margin formula are appropriate for the design. I recomputed every planning number, and they are correct. The four changes:

1. Set H6's δ_R to 25 points, and its reader-set sample size to every reader-set evaluation question, with a floor of 220.
2. Tighten the keep rule's gain test from α = 0.05 to α = 0.01.
3. Treat questions that share an answering document as one cluster, in the decision tests and in the bootstrap.
4. Record each change's target metric in the ledger before its scored run starts.

Three smaller clarifications follow under "Clarifications".

## Numbers checked

| Claim in D16 | Recomputed | Result |
|---|---|---|
| H1: 80% power at a true gap of about 22 points (n = 350, SD 0.45, Holm's smallest threshold at m = 3) | 22.1 points | Correct |
| H6: 80% power at about 33 points (δ_R = 25, n = 330, SD 0.5) | 33.2 points | Correct |
| Guard margins at σ_d = 0.30: 5, 6, 12 and 12 points | 5, 6, 12, 12 (multiplier 1.645 + 1.464 = 3.11) | Correct |
| A null change is kept 4–5% of the time; 39–46% over 12 null decisions | 0.04–0.05; 0.387–0.460 | Correct |
| S6: σ̂_d² = (2/3) · mean(v_i) | The sample variance of three Bernoulli runs is unbiased for p_i(1 − p_i), and the variance of the difference of two independent three-run means is 2p_i(1 − p_i)/3 | Correct (see clarification C1 on missing runs) |
| H4: 42 of 42 gives p = 0.9⁴² ≈ 0.012 | 0.0120 | Correct |

## Decisions

### R1. H6: δ_R = 25 points; every reader-set evaluation question, at least 220

**δ_R = 25 points**, as the design recommends.
- A2 has no access control and openCG's own top-10 recall is 92.5–95.9% on v1.0.0, so A2 will usually show `demo-reader` the confidential document, and the shared instruction tells the model to use it. A3 never shows it. A gap of 50 points or more is the realistic expectation.
- Testing against 0 would confirm something nobody doubts. Twenty-five points is a claim a bank would find meaningful, and it is still well powered.

**Sample size: every reader-set evaluation question, no subsampling, and at least 220.**
- With SD 0.5 and Holm's smallest threshold at m = 3, 80% power needs 98 questions at a true gap of 40 points, 221 at 35, and 882 at 30.
- The decided counts give about 330, which is 80% power at 33 points. A floor of 220 keeps 80% power at 35 points if the final evaluation set comes in smaller than planned. Below 220, H6 should be re-planned before pre-registration, not run underpowered.

**Before `hypotheses.yaml` is written:** the calibration audit (task 7.2) measures how often A3 deflects without setting `abstain`. Those answers count as "answered otherwise", which lowers A3's withheld rate. If A3's development-slice withheld rate is below 60%, revisit δ_R with the owner before pre-registration. Doing so is legitimate because development questions never enter the evaluation set. Once `hypotheses.yaml` is on `main`, δ_R doesn't move.

### R2. Gain test at α = 0.01

This answers the question D16 leaves open for the reviewer.

At α = 0.05 with one model, a change that does nothing is kept 4–5% of the time. Across the dozen sequential keep decisions S8 expects, the chance of keeping at least one useless change is 39–46%, if every candidate were useless. Each kept change becomes the next reference row, so a false keep also moves the baseline. That rate is too high for a published benchmark.

| Gain test α | 80% power at a true gain of (n = 350, σ_d = 0.30) | Chance of at least one false keep over 12 null decisions |
|---|---|---|
| 0.05 (current) | 4.0 points | 39–46% |
| **0.01 (recommended)** | **5.1 points** | **9–11%** |
| 0.005 | 5.5 points | 5–6% |

α = 0.01 cuts the compounded false-keep rate by about four times, for about one point of detectable gain. The guards stay at α = 0.05: they protect against harm, and tightening them would block good changes more often.

**Update:** S5 condition 1, the S5 "Under no change" bullets, `hypotheses.yaml`'s keep-rule table, and the keep-rule code and its tests.

### R3. Cluster by answering document

D16 treats questions as independent. In corpus v1.0.0, the 345 questions have 296 distinct answering documents; 40 documents have more than one question, and one has six. Questions about the same document fail together when retrieval misses it. That positive correlation makes per-question standard errors too small. v1.1.0 adds unanswerable questions anchored on `near_doc` and supersession pairs, so clustering will grow.

**The size of the effect.** For v1.0.0, Σm²/n = 1.38. The design effect is 1 + (1.38 − 1)·ρ: at most 1.38, and about 1.1 at a within-document correlation of 0.3. This is small, but it is in the anti-conservative direction for every test.

**Recommendation:**
- **Cluster key:** a question's `answer_doc`. Unanswerable questions use `near_doc`. A superseded document and its successor share one cluster (the current document's ID).
- **Decision tests (S3):** use a cluster-robust paired t-test. The point estimate stays mean(d_i) over questions. Its variance is G/(G − 1) · Σ_g (Σ_{i∈g} (d_i − d̄))² / n², with G − 1 degrees of freedom. When every cluster has one question, this reduces to the current test.
- **Bootstrap (S2):** resample clusters, not questions, keeping runs together.
- **Scorecard:** report G and the estimated design effect for each gated subset.
- **Margins (S5, S6):** estimate σ̂_d with clusters, and scale the planning margins by √(design effect) if it exceeds 1.1.

### R4. Fix the target metric before the run

S5 lets a change's proposal name a gated metric other than entitled accuracy as its gain target. If the target can be chosen after the scored run is seen, the four gated metrics become four chances at a gain, and the effective α is up to four times higher.

**Recommendation:** the ledger records the change's target metric before its first scored run, taken from its proposal. `bench-report` refuses a keep decision whose target doesn't match the ledger. A proposal that names no target uses entitled accuracy.

## Clarifications

- **C1. S6 with missing runs.** When a question has two non-missing runs, v_i still estimates p_i(1 − p_i), but its mean has variance p_i(1 − p_i)/2. Use σ̂_d² = mean over questions of v_i · (1/r_i + 1/3), where r_i is the number of non-missing runs. A question with fewer than two runs can't give a v_i and is left out. With no missing runs, this reduces to (2/3) · mean(v_i).
- **C2. σ̂_d per gated metric.** S6 says σ̂_d is estimated from A3's runs. Make explicit that it is estimated separately for each gated metric, over that metric's subset and indicator: withheld for the reader set, abstain for unanswerable. Each margin is then computed with its own σ̂_d, subject to "never lowered".
- **C3. "Met" without "confirmed".** H1 and H6 are reported as "met" on the point estimate. The scorecard should always show "met, not confirmed" when Holm doesn't reject, so a reader can't take a met-but-unconfirmed result as a finding.

## Agreed as designed (no change)

- **Unit and score.** The question is the unit, scored as the mean of three runs, with paired differences over questions present in both arms.
- **Paired t-test.** With n of about 330–350 bounded differences in thirds, the mean is close to normal. The cluster bootstrap reported beside it is a check on that.
- **Holm.** Holm–Bonferroni with a fixed m = 3, where a withheld test enters with p = 1. Holm is valid under any dependence, including H1's two tests sharing A3.
- **Keep rule.** Intersection–union across the plan's models and guards, so no multiplicity adjustment is needed. The non-inferiority margins are fixed before the baseline and never lowered.
- **Descriptive tests.** H2, H4 and H5 stay descriptive. The counts can't support confirmation, and the design says so.
- **Missing data.** The 5% rule plus the Manski bound shown beside complete-case results. Complete-case assumes missingness unrelated to the outcome; the bound is the right companion to that.
- **Bias statement.** S8's statement of adaptive selection and oracle routing. R2 reduces the first; the public-benchmark follow-up remains the outside check.

## Non-blocking suggestion

Over many keep decisions, the evaluation set itself becomes tuned. When `add-public-benchmarks` lands, or at the next corpus release, re-run the latest reference row and the original baseline on new questions only. That checks that the cumulative gain holds outside the reused evaluation set.
