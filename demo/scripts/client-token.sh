#!/usr/bin/env bash
# client-token.sh CLIENT_ID: print a client-credentials access token for a demo
# service account, for demo/scripts/corpus.py to read from a pipe. Not for a
# terminal: the token is a credential (short-lived, dev only).
set -euo pipefail
# shellcheck source=demo/scripts/common.sh
source "$(cd "$(dirname "$0")" && pwd)/common.sh"
require_dev
[ -n "${1:-}" ] || die "usage: client-token.sh CLIENT_ID"
client_token "$1"
