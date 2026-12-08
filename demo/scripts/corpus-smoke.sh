#!/usr/bin/env bash
# make demo-corpus-smoke [CORPUS=juniper-bay[@<version>]] [CORPUS_DIR=<path>]
#
# Checks a seeded bulk corpus (add-demo-corpus) without calling a chat model
# (retrieval still embeds each question with the stack's embedding model):
# 1. the corpus asked for is the one the last corpus seed loaded (a CORPUS_DIR
#    checkout edited since then is a different corpus);
# 2. live corpus documents per folder and classification match the catalogue;
# 3. every corpus question, retrieved as demo-reader, returns no confidential
#    fragment and no corpus fragment with a leak term of a confidential fact
#    (any hit fails);
# 4. every question, retrieved as the persona its domain names, is checked for its
#    answering document; the hit rate is reported, never failed on.
# Not run in CI: CI never downloads the corpus.
set -euo pipefail
# shellcheck source=demo/scripts/common.sh
source "$(cd "$(dirname "$0")" && pwd)/common.sh"

require_dev
[ -n "${CORPUS:-}${CORPUS_DIR:-}" ] || CORPUS=juniper-bay
export CORPUS CORPUS_DIR
corpus_vars="$("${CORPUS_PY[@]}" prepare)" || die "corpus not available"
eval "$corpus_vars"

live="$(sql "SELECT count(*) FROM opencg.entity WHERE starts_with(source_uri, 'git://opencg-corpus-') AND tombstoned_at IS NULL")"
[ "$live" != "0" ] || die "no corpus is seeded; run make demo-seed CORPUS=$CORPUS_LABEL first"

seeded="$(cat "$CORPUS_SEEDED" 2>/dev/null || true)"
if [ -z "$seeded" ] && [ "$CORPUS_PINNED" = 1 ]; then
  say "no record of which corpus was seeded (an older or unfinished seed); assuming $CORPUS_LABEL, the counts check follows"
elif [ "$seeded" != "$CORPUS_REL" ]; then
  die "the stack holds ${seeded:-an unrecorded corpus}, not $CORPUS_LABEL (demo/.corpus/$CORPUS_REL). A CORPUS_DIR checkout edited since it was seeded counts as a different corpus. Seed this one first: make demo-seed with the same CORPUS or CORPUS_DIR"
fi

check_corpus_counts
"${CORPUS_PY[@]}" smoke "$DEMO/.corpus/$CORPUS_REL" "$PIPELINE_URL"
