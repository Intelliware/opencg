#!/usr/bin/env bash
# CLI over the smoke fixture helpers, for callers outside run.sh (the admin UI
# Playwright global setup). Set OPENCG_E2E=1 to include the e2e overlay;
# OPENCG_TEST_AUTH_MODE (default oidc) picks the auth overlay (see lib.sh).
#
#   tests/smoke/fixture.sh up                       # apply the overlay(s) to a running stack
#   tests/smoke/fixture.sh restore                  # drop them again (services back to .env settings)
#   tests/smoke/fixture.sh sql QUERY                # run a query in Postgres, print rows (tA, "|")
#   tests/smoke/fixture.sh create RUN_ID [stub|cloud]
#   tests/smoke/fixture.sh ingest RUN_ID [stub|cloud] [CLASSIFICATION]
#   tests/smoke/fixture.sh induce RUN_ID [stub|cloud]   # propose kinds from the copy's concepts
#   tests/smoke/fixture.sh remove RUN_ID
#   tests/smoke/fixture.sh paths  RUN_ID            # prints dir=… and prefix=…
#   tests/smoke/fixture.sh prune  [KEEP_ID…]        # prune earlier copies (no deadline)
#   tests/smoke/fixture.sh adopt  [--yes]           # once: let the prune remove copies made
#                                                   # before fixture commits were recorded (asks first)
set -euo pipefail

# shellcheck source=tests/smoke/lib.sh
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"

usage() {
  sed -n '2,16p' "$0" >&2
  exit 2
}

[ $# -ge 1 ] || usage
command="$1"
shift

case "$command" in
  up)
    # The only branch that runs the Keycloak preflight (stderr only); the others
    # use a running stack, and `sql` prints rows the e2e suite parses.
    smoke_preflight
    "${COMPOSE[@]}" up -d --wait "${OVERLAY_SERVICES[@]}"
    exit 0
    ;;
  restore)
    "${COMPOSE[@]}" rm -sf smoke-chat >/dev/null 2>&1 || true
    # Back to what .env says: drop the forced test mode, recreate the services
    # whose settings the overlays changed, and stop the bundled Keycloak unless
    # .env itself runs oidc. .env.keycloak only when it exists: compose exits on
    # a missing --env-file, and a none-mode e2e run has none.
    env_files=(--env-file "$ROOT/.env")
    if [ -f "$ROOT/.env.keycloak" ]; then
      env_files+=(--env-file "$ROOT/.env.keycloak")
    fi
    env -u OPENCG__AUTH__MODE docker compose -f "$ROOT/infra/compose/docker-compose.yml" \
      "${env_files[@]}" --profile dev up -d --wait pipeline ingestion mcp-server admin-ui
    if [ "$(OPENCG__AUTH__MODE='' cfg OPENCG__AUTH__MODE none)" != "oidc" ]; then
      docker compose -f "$ROOT/infra/compose/docker-compose.yml" "${env_files[@]}" \
        --profile dev --profile idp rm -sf keycloak >/dev/null 2>&1 || true
    fi
    exit 0
    ;;
  prune)
    # Tokens only if the running pipeline is in oidc mode (fixture_prune decides).
    auth_init
    # The prune runs in the background, in its own process group: bash runs a
    # trap only once its foreground command returns, so a TERM would otherwise
    # wait for prune.py's request to finish. The EXIT trap stops that group,
    # then the in-container helper, then removes the token files; INT and TERM
    # exit through it.
    prune_pid=""
    stop_prune() {
      local tries=0
      if [ -n "$prune_pid" ]; then
        kill -TERM -- "-$prune_pid" >/dev/null 2>&1 || true
        # Reaped first: a zombie leader still counts as a group member (Linux).
        wait "$prune_pid" 2>/dev/null || true
        while kill -0 -- "-$prune_pid" >/dev/null 2>&1; do
          if [ "$tries" -ge 50 ]; then
            kill -KILL -- "-$prune_pid" >/dev/null 2>&1 || true
            break
          fi
          sleep 0.1
          tries=$((tries + 1))
        done
        kill_prune_helpers
      fi
      auth_cleanup
    }
    trap stop_prune EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    set -m
    fixture_prune "$@" </dev/null &
    prune_pid=$!
    set +m
    status=0
    wait "$prune_pid" || status=$?
    prune_pid=""
    exit "$status"
    ;;
  adopt)
    fixture_adopt "$@"
    exit 0
    ;;
  sql)
    [ $# -eq 1 ] || usage
    "${COMPOSE[@]}" exec -T postgres \
      sh -c 'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -F "|" -c "$1"' sh "$1" \
      | tr -d '\r'
    exit 0
    ;;
esac

[ $# -ge 1 ] || usage
run_id="$1" mode="${2:-stub}" classification="${3:-internal}"
[[ "$run_id" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "RUN_ID must match [A-Za-z0-9_-]+" >&2; exit 2; }
case "$mode" in stub | cloud) ;; *) usage ;; esac

case "$command" in
  create) fixture_create "$run_id" "$mode" ;;
  ingest) fixture_ingest "$run_id" "$mode" "$classification" ;;
  induce) fixture_induce "$run_id" "$mode" ;;
  remove) fixture_remove "$run_id" ;;
  paths) printf 'dir=%s\nprefix=%s\n' "$(fixture_dir "$run_id")" "$(fixture_prefix "$run_id")" ;;
  *) usage ;;
esac
