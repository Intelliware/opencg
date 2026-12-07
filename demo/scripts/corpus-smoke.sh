#!/usr/bin/env bash
# make demo-corpus-smoke [CORPUS=juniper-bay[@<version>]] [CORPUS_DIR=<path>]
#
# Checks a seeded bulk corpus (add-demo-corpus) without calling any model:
# 1. live corpus documents per folder and classification match the catalogue;
# 2. every corpus question, retrieved as demo-reader, returns no confidential
#    fragment and no corpus fragment with a leak term of a confidential fact
#    (any hit fails);
# 3. every question, retrieved as the persona its domain names, is checked for its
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

check_corpus_counts
"${CORPUS_PY[@]}" smoke "$DEMO/.corpus/$CORPUS_REL" "$PIPELINE_URL"
