#!/usr/bin/env bash
# client-secret.sh CLIENT_ID: print a demo service account's client secret, for the
# benchmark harness to read from a pipe once at start (add-benchmark-harness, D14).
# Not for a terminal: the secret is a credential (dev only). The harness then gets
# tokens straight from Keycloak's token endpoint and never calls kcadm again.
set -euo pipefail
# shellcheck source=demo/scripts/common.sh
source "$(cd "$(dirname "$0")" && pwd)/common.sh"
# refuse before anything else, so a secret never reaches a terminal or its scrollback
[ ! -t 1 ] || die "client-secret.sh prints a credential: pipe it to a program, not a terminal"
require_dev
[ -n "${1:-}" ] || die "usage: client-secret.sh CLIENT_ID"
client_secret "$1"
