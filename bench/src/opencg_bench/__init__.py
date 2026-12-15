"""openCG's benchmark harness (add-benchmark-harness).

Measures openCG against closed book, long context and plain RAG on the same
answering model (gemma4:31b in the pre-registered plan) on the Juniper Bay corpus, with deterministic scorers and a pre-registered statistical method. See
openspec/changes/add-benchmark-harness/design.md for every decision referenced
in this package as D1-D16.
"""

__version__ = "0.1.0"

# The scorer version is recorded with every scorecard. Bump it on any change to
# scoring, leak matching, citation normalisation or statistics (design D6); every
# published row must then be re-scored.
# 2: the seven corpus-review rules (units, number words, phrases, reader); 2.1: answer
# leaks are also matched in a missing conversation's ending text (report.answer_text);
# 2.2: the scorer 2 review's fixes (design D6, "Scorer 2.2"); 2.3: the scorer 2.2
# review's fixes (design D6, "Scorer 2.3"); 2.4: the scorer 2.3 review's fixes (design D6,
# "Scorer 2.4"); 2.5: a unit after modifier words counts for reader-set disclosure and
# leaks too (design D6, "Scorer 2.5"); 2.6: the approving review's scorer cases (design D6,
# "Scorer 2.6"); 2.7: an `opencg/lookup_graph` result's documents and link endpoints
# count by the classification their repository implies (add-document-links, design D12).
SCORER_VERSION = "2.7"
