#!/usr/bin/env bash
# Deterministic end-to-end verification for an already-built healthy dev stack.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=tests/smoke/lib.sh
source "$ROOT/tests/smoke/lib.sh"

# PIPELINE_URL, QDRANT_URL and psql_value come from lib.sh.
INGESTION_URL="${INGESTION_URL:-http://localhost:$(cfg OPENCG__INGESTION__HOST_PORT 8100)}"
MCP_URL="${MCP_URL:-http://localhost:$(cfg OPENCG__MCP__HOST_PORT 8181)}"
# SMOKE_OBS=1 (`make smoke-obs`) also applies the OPTIONAL observability overlay
# and checks Prometheus, Tempo, Loki and Grafana after the default smoke.
SMOKE_OBS="${SMOKE_OBS:-0}"
PROMETHEUS_URL="${PROMETHEUS_URL:-http://localhost:$(cfg OPENCG__PROMETHEUS__HOST_PORT 9090)}"
TEMPO_URL="${TEMPO_URL:-http://localhost:$(cfg OPENCG__TEMPO__HOST_PORT 3200)}"
LOKI_URL="${LOKI_URL:-http://localhost:$(cfg OPENCG__LOKI__HOST_PORT 3100)}"
ALERTMANAGER_URL="${ALERTMANAGER_URL:-http://localhost:$(cfg OPENCG__ALERTMANAGER__HOST_PORT 9093)}"
GRAFANA_URL="${GRAFANA_URL:-http://localhost:$(cfg OPENCG__GRAFANA__HOST_PORT 3030)}"
SMOKE_OBS_WAIT_SECONDS="${SMOKE_OBS_WAIT_SECONDS:-120}"
if [ "$SMOKE_OBS" = "1" ]; then
  SMOKE_TIMEOUT_SECONDS="${SMOKE_TIMEOUT_SECONDS:-600}"
else
  SMOKE_TIMEOUT_SECONDS="${SMOKE_TIMEOUT_SECONDS:-300}"
fi
SMOKE_INGEST_TIMEOUT_SECONDS="${SMOKE_INGEST_TIMEOUT_SECONDS:-120}"
SMOKE_IDP_TIMEOUT_SECONDS="${SMOKE_IDP_TIMEOUT_SECONDS:-180}"
SMOKE_TOKEN_TIMEOUT_SECONDS="${SMOKE_TOKEN_TIMEOUT_SECONDS:-60}"
SMOKE_PRUNE_TIMEOUT_SECONDS="${SMOKE_PRUNE_TIMEOUT_SECONDS:-120}"
SMOKE_CHAT_MODE="${SMOKE_CHAT_MODE:-stub}"
RUN_ID="$(date -u +%Y%m%d%H%M%S)-$$"
FIXTURE_DIR="$(fixture_dir "$RUN_ID")"
SOURCE_PREFIX="$(fixture_prefix "$RUN_ID")"
# A second copy, ingested as confidential:legal (oidc mode only).
LEGAL_RUN_ID="$RUN_ID-legal"
LEGAL_PREFIX="$(fixture_prefix "$LEGAL_RUN_ID")"
LEGAL_PHRASE="lgl$(printf '%s' "$RUN_ID" | tr -dc '0-9')"
# A third copy with two versions of one document (supersession).
VERSIONS_RUN_ID="$RUN_ID-versions"
VERSIONS_PREFIX="$(fixture_prefix "$VERSIONS_RUN_ID")"
VERSIONS_PHRASE="ver$(printf '%s' "$RUN_ID" | tr -dc '0-9')"
# A fourth copy, ingested over HTTP so its run is recorded (durable run history).
RUNS_RUN_ID="$RUN_ID-runs"
# A two-chunk document for the enrichment worker's relationship inference.
ENRICH_RUN_ID="$RUN_ID-enrich"
# One-word run tokens: every chunk of a copy carries its token, and every query
# that asserts on a copy's content includes it (design D1).
RUN_TOKEN="$(fixture_token "$RUN_ID")"
LEGAL_TOKEN="$(fixture_token "$LEGAL_RUN_ID")"
# Document-link fixtures (oidc mode only): an internal methodology that refers to
# a confidential:legal schedule, each in its own repository.
LINKS_RUN_ID="$RUN_ID-links"
LINKS_LEGAL_RUN_ID="$RUN_ID-links-legal"
METHOD_DOC_ID="smoke-method-$RUN_ID"
SCHEDULE_DOC_ID="smoke-schedule-$RUN_ID"
# Principals the bundled Keycloak gives the client-credentials accounts.
SMOKE_PRINCIPAL="service-account-opencg-smoke"
READER_PRINCIPAL="service-account-opencg-smoke-reader"
START_SECONDS=$SECONDS
SMOKE_STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
# Loki queries look at lines written since the smoke started (nanoseconds).
SMOKE_START_NS="$(date +%s)000000000"
ACTIVE_PID=""
ACTIVE_NAME=""
ACTIVE_HINT=""
ACTIVE_STARTED=0
STAGE_TIMER=""
OVERALL_TIMER=""
STAGE_LOG=""
PRUNE_PENDING=0
# Set while ingestion runs on the chat stub (the durable-runs step); cleanup()
# puts it back on the smoke configuration.
INGESTION_ON_STUB=0
# Quoted run IDs the durable-runs step recorded and has not deleted yet.
DURABLE_RUN_IDS=""

say() { printf '\n\e[1;36m▌ %s\e[0m\n' "$*"; }
pass() { printf '✓ %s\n' "$*"; }
fail() { printf '✗ %s\n' "$*" >&2; exit 1; }
SKIPPED_AUTH=()
# skip_auth STAGE: in none mode, name an auth stage that did not run.
skip_auth() {
  SKIPPED_AUTH+=("$1")
  printf '\e[33m○ skipped (OPENCG_TEST_AUTH_MODE=none): %s\e[0m\n' "$1"
}
oidc() { [ "$TEST_AUTH_MODE" = "oidc" ]; }

if [ "${SMOKE_DRY_RUN:-0}" = "1" ]; then
  case "$SMOKE_CHAT_MODE" in
    stub)
      printf 'mode=stub external_chat=false max_documents=10 max_chunks=20 timeout=%s auth=%s\n' \
        "$SMOKE_TIMEOUT_SECONDS" "$TEST_AUTH_MODE"
      ;;
    cloud)
      printf 'mode=cloud external_chat=true max_documents=1 max_chunks=2 timeout=%s auth=%s\n' \
        "$SMOKE_TIMEOUT_SECONDS" "$TEST_AUTH_MODE"
      ;;
    *)
      fail "SMOKE_CHAT_MODE must be 'stub' or 'cloud'"
      ;;
  esac
  exit 0
fi
case "$SMOKE_CHAT_MODE" in
  stub | cloud) ;;
  *) fail "SMOKE_CHAT_MODE must be 'stub' or 'cloud'" ;;
esac
if [ "$SMOKE_OBS" = "1" ] && [ "$SMOKE_CHAT_MODE" != "stub" ]; then
  fail "smoke-obs runs with the deterministic chat stub only (SMOKE_CHAT_MODE=stub)"
fi

kill_ingestion_children() {
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    for proc in /proc/[0-9]*; do
      cmd=$(tr "\0" " " < "$proc/cmdline" 2>/dev/null || true)
      case "$cmd" in
        *"opencg_ingestion.cli git"*) kill "${proc##*/}" 2>/dev/null || true ;;
      esac
    done
  ' >/dev/null 2>&1 || true
}

# reap_stage_leader: reap the stage's leader once it has exited. Until it is
# reaped, a zombie leader still counts as a member of its process group (on
# Linux), so `kill -0 -- -PGID` would keep succeeding after every process died.
reap_stage_leader() {
  case "$(ps -o stat= -p "$ACTIVE_PID" 2>/dev/null || true)" in
    "" | *Z*) wait "$ACTIVE_PID" 2>/dev/null || true ;;
  esac
}

# stop_timer PID: stop a timer that runs as its own process group, its sleep
# included. A child forked at the instant the first TERM is sent can miss that
# signal and outlive its parent, so the TERM is repeated until the group is
# empty (KILL after 2 s). The timer itself is reaped first, so only real
# stragglers keep the loop going.
stop_timer() {
  local pid=$1 tries=0
  kill -TERM -- "-$pid" >/dev/null 2>&1 || true
  wait "$pid" 2>/dev/null || true
  while kill -0 -- "-$pid" >/dev/null 2>&1; do
    if [ "$tries" -ge 20 ]; then
      kill -KILL -- "-$pid" >/dev/null 2>&1 || true
      break
    fi
    kill -TERM -- "-$pid" >/dev/null 2>&1 || true
    sleep 0.1
    tries=$((tries + 1))
  done
}

# stop_stage: stop the active stage's timer, then its whole process group
# (TERM, then KILL after a 5 s grace), and wait until the group is gone.
# Waiting on the stage's subshell alone isn't enough: it dies at once on TERM
# while its children (prune.py, docker compose exec) may not.
stop_stage() {
  if [ -n "$STAGE_TIMER" ]; then
    stop_timer "$STAGE_TIMER"
    STAGE_TIMER=""
  fi
  if [ -n "$ACTIVE_PID" ]; then
    local tries=0
    kill -TERM -- "-$ACTIVE_PID" >/dev/null 2>&1 || true
    reap_stage_leader
    while kill -0 -- "-$ACTIVE_PID" >/dev/null 2>&1; do
      if [ "$tries" -eq 50 ]; then
        kill -KILL -- "-$ACTIVE_PID" >/dev/null 2>&1 || true
      elif [ "$tries" -ge 70 ]; then
        printf '✗ stage process group %s still running after KILL\n' "$ACTIVE_PID" >&2
        break
      fi
      sleep 0.1
      reap_stage_leader
      tries=$((tries + 1))
    done
    wait "$ACTIVE_PID" 2>/dev/null || true
    ACTIVE_PID=""
  fi
}

# in_runner: true only in the runner's own shell (BASH_SUBSHELL is 0, not a fork). The timers and stages are
# forks of it that inherit its EXIT/TERM traps until bash resets them; a group
# TERM landing in that window (an instant stage) would run the cleanup in the
# fork, which prints "interrupted" and deletes the stage log the runner still
# has to read. Every trap body is gated on this.
#
# BASHPID is the process's own pid, read from the kernel, so it is right even
# in a fork that has not yet bumped BASH_SUBSHELL (bash 3.2 has no BASHPID, so
# it falls back to BASH_SUBSHELL alone).
in_runner() {
  [ "$BASH_SUBSHELL" = 0 ] && [ "${BASHPID:-$$}" = "$$" ]
}

# interrupted_stage: when the runner stops (Ctrl-C, TERM, the overall
# deadline) while a stage is running, stop the stage and report it as
# run_timed reports a failed one: its log, the resume hint, the time it ran.
interrupted_stage() {
  in_runner || return 0
  [ -n "$ACTIVE_PID" ] || return 0
  stop_stage
  if [ -n "$STAGE_LOG" ]; then
    cat "$STAGE_LOG" >&2
  fi
  if [ -n "$ACTIVE_HINT" ]; then
    printf '  to resume: %s\n' "$ACTIVE_HINT" >&2
  fi
  printf '✗ %s interrupted after %ss\n' "$ACTIVE_NAME" "$((SECONDS - ACTIVE_STARTED))" >&2
}

cleanup() {
  local status=$?
  in_runner || return "$status"
  interrupted_stage
  stop_stage
  if [ "$PRUNE_PENDING" = 1 ]; then
    kill_prune_helpers
  fi
  kill_ingestion_children
  fixture_remove "$RUN_ID"
  fixture_remove "$LEGAL_RUN_ID"
  fixture_remove "$LINKS_RUN_ID"
  fixture_remove "$LINKS_LEGAL_RUN_ID"
  fixture_remove "$VERSIONS_RUN_ID"
  fixture_remove "$RUNS_RUN_ID"
  if [ "$INGESTION_ON_STUB" = 1 ]; then
    "${COMPOSE[@]}" up -d --no-deps --force-recreate ingestion >/dev/null 2>&1 || true
  fi
  if [ -n "$DURABLE_RUN_IDS" ]; then
    psql_value "DELETE FROM opencg.ingestion_run WHERE run_id IN ($DURABLE_RUN_IDS)" >/dev/null 2>&1 || true
  fi
  fixture_remove "$ENRICH_RUN_ID"
  dcr_cleanup
  auth_cleanup
  if [ -n "$OVERALL_TIMER" ]; then
    stop_timer "$OVERALL_TIMER"
  fi
  if [ -n "$STAGE_LOG" ]; then
    rm -f "$STAGE_LOG"
  fi
  if [ -n "${OSSIE_OUT:-}" ]; then
    rm -f "$OSSIE_OUT"
  fi
  return "$status"
}

# Before the cleanup trap and the overall timer: a refused preflight (Keycloak
# secrets left in .env, a missing .env.keycloak outside dev/test) runs no
# compose command at all.
smoke_preflight || exit 1

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
auth_init

# The overall timer runs as its own process group (job control on for the
# launch only), so cleanup() can stop it and its sleep together. Its sleep has
# no stdout or stderr, so nothing it leaves holds run.sh's output open (a pipe
# such as `make smoke | tee` would wait).
set -m
(
  sleep "$SMOKE_TIMEOUT_SECONDS" >/dev/null 2>&1
  printf '\n✗ full smoke exceeded %ss overall deadline\n' "$SMOKE_TIMEOUT_SECONDS" >&2
  kill -TERM "$$"
) &
OVERALL_TIMER=$!
set +m

# run_timed [--hint TEXT] NAME SECONDS COMMAND...: run COMMAND as a stage with
# its own deadline, capped at the overall budget left. The stage runs in its own
# process group, so a timeout or an exit stops everything it started. On
# failure, TEXT (if given) says how to resume.
run_timed() {
  local hint=""
  if [ "$1" = "--hint" ]; then
    hint=$2
    shift 2
  fi
  local name=$1
  local timeout=$2
  shift 2
  local started=$SECONDS
  local remaining=$((SMOKE_TIMEOUT_SECONDS - (SECONDS - START_SECONDS)))
  say "$name"
  if [ "$remaining" -le 0 ]; then
    if [ -n "$hint" ]; then
      printf '  to resume: %s\n' "$hint" >&2
    fi
    fail "$name: no time left in the ${SMOKE_TIMEOUT_SECONDS}s overall budget"
  fi
  if [ "$timeout" -gt "$remaining" ]; then
    timeout=$remaining
  fi
  # One log per stage: drop the previous stage's before making the next.
  if [ -n "$STAGE_LOG" ]; then
    rm -f "$STAGE_LOG"
  fi
  STAGE_LOG="$(mktemp)"
  ACTIVE_NAME=$name ACTIVE_HINT=$hint ACTIVE_STARTED=$started
  # Job control only for these launches: the stage and its timer each get
  # their own process group, so each can be stopped with everything it started.
  set -m
  "$@" >"$STAGE_LOG" 2>&1 </dev/null &
  ACTIVE_PID=$!
  # The timer's sleep must not hold run.sh's stdout and stderr open (a pipe
  # such as `make smoke | tee` would wait for it).
  (
    sleep "$timeout"
    kill -TERM -- "-$ACTIVE_PID" >/dev/null 2>&1 || true
  ) </dev/null >/dev/null 2>&1 &
  STAGE_TIMER=$!
  set +m
  local status
  if wait "$ACTIVE_PID"; then
    ACTIVE_PID=""
    stop_stage
    cat "$STAGE_LOG"
    pass "$name completed in $((SECONDS - started))s"
    return 0
  else
    status=$?
  fi
  stop_stage
  cat "$STAGE_LOG" >&2
  if [ -n "$hint" ]; then
    printf '  to resume: %s\n' "$hint" >&2
  fi
  fail "$name failed after $((SECONDS - started))s (exit $status)"
}

# Wait until COMMAND succeeds, at most SECONDS; print its last output.
wait_until() {
  local seconds=$1
  shift
  local deadline=$((SECONDS + seconds))
  while [ "$SECONDS" -lt "$deadline" ]; do
    if "$@"; then
      return 0
    fi
    sleep 3
  done
  return 1
}

# idp_ready: poll the bundled Keycloak's discovery document until it names the
# issuer the services expect (run_timed enforces the deadline).
idp_ready() {
  local doc
  while true; do
    doc="$(curl -fsS --max-time 5 "$OIDC_ISSUER/.well-known/openid-configuration" 2>/dev/null || true)"
    if [ -n "$doc" ] && printf '%s' "$doc" | python3 -c '
import json, sys
raise SystemExit(0 if json.load(sys.stdin).get("issuer") == sys.argv[1] else 1)
' "$OIDC_ISSUER"; then
      echo "issuer $OIDC_ISSUER is serving discovery"
      return 0
    fi
    sleep 2
  done
}

# fetch_tokens: client-credentials tokens for the three smoke accounts; prints
# each principal and its roles (never the token).
fetch_tokens() {
  local client file
  for client in opencg-smoke opencg-smoke-reader opencg-smoke-legal; do
    file="$(auth_header_file "$client")" || { echo "token request for $client failed" >&2; return 1; }
    sed -n 's/^authorization: Bearer //p' "$file" | python3 -c '
import base64, json, sys
payload = sys.stdin.read().strip().split(".")[1]
claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
print("%s: principal=%s roles=%s aud=%s" % (sys.argv[1], claims.get("preferred_username"), claims.get("roles"), claims.get("aud")))
' "$client"
  done
}

if oidc; then
  say "Start the bundled Keycloak (profile idp)"
  "${COMPOSE[@]}" up -d keycloak
  run_timed "idp: Keycloak ready at $OIDC_ISSUER" "$SMOKE_IDP_TIMEOUT_SECONDS" idp_ready
else
  # Prove the open mode needs no IdP: stop a Keycloak an earlier oidc run left.
  "${COMPOSE[@]}" --profile idp rm -sf keycloak >/dev/null 2>&1 || true
fi

if [ "$SMOKE_OBS" = "1" ]; then
  say "Apply the smoke + observability overlays (auth=$TEST_AUTH_MODE; chat stub, fixture mount, Prometheus, Tempo, Loki, Grafana)"
  "${COMPOSE[@]}" up -d --wait "${OVERLAY_SERVICES[@]}" otel-collector prometheus tempo loki grafana
else
  say "Apply the smoke overlay (auth=$TEST_AUTH_MODE; chat stub, fixture mount)"
  "${COMPOSE[@]}" up -d --wait "${OVERLAY_SERVICES[@]}"
fi

if oidc; then
  say "Keycloak secrets reach only Keycloak and Postgres (names only)"
  check_keycloak_secret_isolation || fail "a container holds the wrong Keycloak secrets (see above)"
  pass "no openCG service holds a Keycloak-only variable; postgres holds only the database password"
fi

say "Each container holds only the settings compose gives it (names only)"
check_service_env || fail "a container's environment doesn't match the compose configuration (see above)"
pass "every running service holds exactly its compose settings and its image's"

if oidc; then
  run_timed "token: client credentials for opencg-smoke, -reader, -legal" \
    "$SMOKE_TOKEN_TIMEOUT_SECONDS" fetch_tokens
else
  say "Auth stages"
  skip_auth "idp: Keycloak readiness"
  skip_auth "token: client-credentials tokens"
fi

say "Wait for pipeline and smoke dependencies"
for _ in $(seq 1 60); do
  STUB_READY=true
  if [ "$SMOKE_CHAT_MODE" = "stub" ]; then
    "${COMPOSE[@]}" exec -T smoke-chat \
      python -c "import urllib.request; urllib.request.urlopen('http://localhost:11434/healthz')" \
      >/dev/null 2>&1 || STUB_READY=false
  fi
  if curl -fsS "$PIPELINE_URL/readyz" >/dev/null 2>&1 && [ "$STUB_READY" = true ]; then
    break
  fi
  sleep 2
done
curl -fsS "$PIPELINE_URL/readyz"
if [ "$SMOKE_CHAT_MODE" = "stub" ]; then
  "${COMPOSE[@]}" exec -T smoke-chat \
    python -c "import urllib.request; urllib.request.urlopen('http://localhost:11434/healthz')" \
    >/dev/null
fi
pass "pipeline and smoke dependencies are ready"

if oidc; then
  say "Auth: a pipeline call without a token is refused"
  NO_TOKEN_BODY="$(mktemp)"
  NO_TOKEN_CODE="$(curl -s -o "$NO_TOKEN_BODY" -w '%{http_code}' -X POST "$PIPELINE_URL/retrieve" \
    -H 'content-type: application/json' \
    -d '{"correlation_id":"smoke-no-token","identity":{"principal":"local-dev","roles":["admin"],"tenant":"default"},"tool":"retrieve_for_context","query":"amber-context protocol"}')"
  NO_TOKEN_ERR="$(python3 -c '
import json, sys
body = json.load(open(sys.argv[1]))
detail = body.get("detail", body)
print(detail.get("code") if isinstance(detail, dict) else detail)
' "$NO_TOKEN_BODY" 2>/dev/null || true)"
  rm -f "$NO_TOKEN_BODY"
  [ "$NO_TOKEN_CODE" = 401 ] && [ "$NO_TOKEN_ERR" = token_missing ] \
    || fail "POST /retrieve without a token returned $NO_TOKEN_CODE code=$NO_TOKEN_ERR (want 401 token_missing)"
  MCP_NO_TOKEN="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$MCP_URL/mcp" \
    -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
    -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"smoke","version":"0"}}}')"
  [ "$MCP_NO_TOKEN" = 401 ] || fail "MCP /mcp without a token returned $MCP_NO_TOKEN (want 401)"
  pass "pipeline 401 code=token_missing and MCP 401 without a token"

  say "Auth: MCP protected-resource metadata names the bundled issuer"
  curl -fsS "$MCP_URL/.well-known/oauth-protected-resource" | python3 -c '
import json, sys
meta = json.load(sys.stdin)
issuer = sys.argv[1]
assert issuer in meta.get("authorization_servers", []), meta
assert meta.get("resource", "").endswith("/mcp"), meta
print("resource=%s authorization_servers=%s" % (meta["resource"], meta["authorization_servers"]))
' "$OIDC_ISSUER" || fail "MCP protected-resource metadata does not name $OIDC_ISSUER"
  pass "protected-resource metadata names $OIDC_ISSUER"

  # The smoke stack runs with OPENCG__ENVIRONMENT=dev, where MCP clients on the
  # developer's machine register themselves. `up -d keycloak` leaves a running
  # container alone, so one started before the entrypoint logged the setting
  # has no line to check: skip that part locally rather than fail (never in CI).
  say "Dynamic client registration (dev): local clients register themselves, others are refused"
  DCR_SETTING="$(idp_registration_setting)"
  case "$(idp_registration_verdict "$DCR_SETTING")" in
    pass) pass "entrypoint logged: realm import sets anonymous client registration $DCR_SETTING" ;;
    skip) printf '\e[33m○ skipped: the keycloak container predates the registration log line; recreate it (docker compose ... up -d --force-recreate keycloak) to check it\e[0m\n' ;;
    *) fail "entrypoint logged anonymous client registration '${DCR_SETTING:-<no line>}' (want 'on for local URIs' with OPENCG__ENVIRONMENT=dev)" ;;
  esac
  DCR_CODE="$(dcr_register local http://localhost:33418/callback)"
  [ "$DCR_CODE" = 201 ] && [ -n "$(dcr_client_id local)" ] \
    || fail "anonymous registration with a localhost redirect URI returned $DCR_CODE (want 201 with a client_id)"
  DCR_DELETE_CODE="$(dcr_delete local)"
  [ "$DCR_DELETE_CODE" = 204 ] \
    || fail "deleting the registered client with its registration access token returned $DCR_DELETE_CODE (want 204)"
  pass "localhost redirect URI: 201, then deleted with its registration access token (204)"
  DCR_CODE="$(dcr_register remote https://registration-check.invalid/cb)"
  [ "$DCR_CODE" = 403 ] && [ -z "$(dcr_client_id remote)" ] \
    || fail "anonymous registration with a non-local redirect URI returned $DCR_CODE (want 403 with no client_id)"
  pass "non-local redirect URI: 403, no client created"
else
  skip_auth "401 without a token"
  skip_auth "MCP protected-resource metadata"
  skip_auth "dynamic client registration"
fi

say "Verify Qdrant client/server compatibility"
CLIENT_VERSION="$("${COMPOSE[@]}" exec -T ingestion uv run python -c \
  "import importlib.metadata; print(importlib.metadata.version('qdrant-client'))")"
SERVER_VERSION="$(curl -fsS "$QDRANT_URL/" | python3 -c \
  'import json,sys; print(json.load(sys.stdin)["version"])')"
python3 - "$CLIENT_VERSION" "$SERVER_VERSION" <<'PY'
import sys

client, server = sys.argv[1:3]
if client.split(".")[:2] != server.split(".")[:2]:
    raise SystemExit(
        f"Qdrant version mismatch: client={client}, server={server}; "
        "major/minor versions must match"
    )
PY
pass "Qdrant client $CLIENT_VERSION matches server $SERVER_VERSION"

# Until the prune succeeds, cleanup() also stops its Qdrant helper in the
# pipeline container (docker exec passes no signal on).
PRUNE_PENDING=1
run_timed --hint "tests/smoke/fixture.sh prune" \
  "Prune earlier smoke runs" "$SMOKE_PRUNE_TIMEOUT_SECONDS" \
  fixture_prune "$RUN_ID" "$LEGAL_RUN_ID"
PRUNE_PENDING=0

say "Record ingestion embedding tokens before the run"
INGEST_EMBED_BEFORE="$(curl -fsS "$INGESTION_URL/metrics" | metrics_sum opencg_tokens_total 'stage="ingest_embed"')" \
  || fail "ingestion /metrics is not reachable at $INGESTION_URL/metrics"
pass "ingestion opencg_tokens_total{stage=\"ingest_embed\"} = $INGEST_EMBED_BEFORE"

say "Construct isolated local Git fixture"
fixture_create "$RUN_ID" "$SMOKE_CHAT_MODE"
pass "fixture ready at $FIXTURE_DIR with source prefix $SOURCE_PREFIX"

if [ "$SMOKE_CHAT_MODE" = "cloud" ]; then
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    test -n "${OPENCG__PROVIDERS__CHAT__BASE_URL:-}" &&
    test -n "${OPENCG__PROVIDERS__CHAT__MODEL:-}" &&
    test -n "${OPENCG__PROVIDERS__CHAT__API_KEY:-}"
  ' || fail "cloud mode requires chat base URL, model, and OPENCG__PROVIDERS__CHAT__API_KEY"
fi

run_timed "Ingest deterministic fixture ($SMOKE_CHAT_MODE chat)" \
  "$SMOKE_INGEST_TIMEOUT_SECONDS" fixture_ingest "$RUN_ID" "$SMOKE_CHAT_MODE"
INGEST_OUTPUT="$(cat "$STAGE_LOG")"
PARENTS="$(printf '%s' "$INGEST_OUTPUT" | sed -n 's/.*Ingested \([0-9][0-9]*\) files.*/\1/p' | tail -1)"
CHUNKS="$(printf '%s' "$INGEST_OUTPUT" | sed -n 's/.*files \/ \([0-9][0-9]*\) chunks.*/\1/p' | tail -1)"
[ -n "$PARENTS" ] && [ -n "$CHUNKS" ] || fail "could not parse ingestion summary"
[ "$CHUNKS" -gt 0 ] && [ "$CHUNKS" -lt 20 ] || fail "fixture produced $CHUNKS chunks; expected 1..19"
if [ "$SMOKE_CHAT_MODE" = "cloud" ]; then
  [ "$PARENTS" -le 1 ] && [ "$CHUNKS" -le 2 ] || fail "cloud canary exceeded bounds"
else
  STUB_REQUESTS="$("${COMPOSE[@]}" exec -T smoke-chat python -c \
    "import json,urllib.request; print(json.load(urllib.request.urlopen('http://localhost:11434/stats'))['chat_requests'])")"
  [ "$STUB_REQUESTS" -ge 1 ] || fail "deterministic chat stub received no requests"
fi
pass "fixture ingested: parents=$PARENTS chunks=$CHUNKS"

if [ "$SMOKE_CHAT_MODE" = "cloud" ]; then
  say "Verify bounded cloud extraction"
  CLOUD_EDGE_COUNT="$(psql_value "
    SELECT count(*)
    FROM opencg.relationship_edge edge
    JOIN opencg.relationship_evidence evidence ON evidence.edge_id = edge.edge_id
    JOIN opencg.entity entity ON entity.entity_id = evidence.entity_id
    WHERE entity.source_uri LIKE '${SOURCE_PREFIX}%'
      AND edge.extractor_version LIKE 'text-extractor/%'
  ")"
  [ "${CLOUD_EDGE_COUNT:-0}" -ge 1 ] || fail "cloud response produced no parseable relationship"

  FOUND_CLOUD_SPAN=false
  for _ in $(seq 1 20); do
    OTEL_LOGS="$("${COMPOSE[@]}" logs --since "$SMOKE_STARTED_AT" otel-collector 2>&1 || true)"
    if grep -q 'pipeline.graph_extract_text' <<<"$OTEL_LOGS" \
      && grep -Eq 'tokens_in.*Int\([1-9][0-9]*\)' <<<"$OTEL_LOGS" \
      && grep -Eq 'tokens_out.*Int\([1-9][0-9]*\)' <<<"$OTEL_LOGS"; then
      FOUND_CLOUD_SPAN=true
      break
    fi
    sleep 1
  done
  [ "$FOUND_CLOUD_SPAN" = true ] || fail "cloud extraction span lacked non-zero token attributes"
  TOTAL_SECONDS=$((SECONDS - START_SECONDS))
  say "Cloud canary PASSED"
  printf 'run_id=%s mode=cloud parents=%s chunks=%s edges=%s duration=%ss\n' \
    "$RUN_ID" "$PARENTS" "$CHUNKS" "$CLOUD_EDGE_COUNT" "$TOTAL_SECONDS"
  exit 0
fi

say "Retrieve current-run context"
RESP="$(acurl -fsS -X POST "$PIPELINE_URL/retrieve" \
  -H 'content-type: application/json' \
  -d "{
    \"correlation_id\": \"smoke-$RUN_ID\",
    \"identity\": {\"principal\":\"local-dev\",\"roles\":[\"admin\",\"reader\"],\"tenant\":\"default\"},
    \"tool\": \"retrieve_for_context\",
    \"query\": \"amber-context protocol $RUN_TOKEN\",
    \"top_k\": 10,
    \"token_budget\": 2000
  }")"
printf '%s' "$RESP" | python3 -c '
import json, sys
payload = json.load(sys.stdin)
prefix = sys.argv[1]
assert any(item["source_uri"].startswith(prefix) for item in payload["fragments"]), payload
' "$SOURCE_PREFIX"
pass "retrieve returned current-run context"

say "Verify retrieval audit row"
AUDIT_COUNT="$(acurl -fsS "$PIPELINE_URL/audit/recent?limit=20" | python3 -c '
import json, sys
run_id = sys.argv[1]
print(sum(item["correlation_id"] == f"smoke-{run_id}" for item in json.load(sys.stdin)["items"]))
' "$RUN_ID")"
[ "$AUDIT_COUNT" -ge 1 ] || fail "no current-run audit row found"
pass "current-run retrieval audit row present"

say "Verify weekly audit_log partitions and cloned immutability trigger"
NEXT_WEEK_PART="$(psql_value "
  SELECT 'audit_log_p' || to_char(
    date_trunc('week', now() AT TIME ZONE 'UTC') + interval '7 days',
    'YYYYMMDD'
  )
")"
NEXT_WEEK_OID="$(psql_value "
  SELECT c.oid::text
  FROM pg_inherits i
  JOIN pg_class c ON c.oid = i.inhrelid
  WHERE i.inhparent = 'opencg.audit_log'::regclass
    AND c.relname = '$NEXT_WEEK_PART'
")"
[ -n "$NEXT_WEEK_OID" ] || fail "expected weekly partition opencg.$NEXT_WEEK_PART does not exist"
CLONED_TRIGGER="$(psql_value "
  SELECT count(*)
  FROM pg_trigger
  WHERE tgrelid = '$NEXT_WEEK_OID'::oid
    AND tgname = 'audit_log_no_update'
    AND tgparentid <> 0
")"
[ "${CLONED_TRIGGER:-0}" -ge 1 ] \
  || fail "opencg.$NEXT_WEEK_PART lacks cloned audit_log_no_update trigger"
AUDIT_ROW_PART="$(psql_value "
  SELECT c.relname
  FROM opencg.audit_log a
  JOIN pg_class c ON c.oid = a.tableoid
  WHERE a.correlation_id = 'smoke-$RUN_ID'
  ORDER BY a.id DESC
  LIMIT 1
")"
[ -n "$AUDIT_ROW_PART" ] || fail "no audit_log row in Postgres for smoke-$RUN_ID"
if [ "$AUDIT_ROW_PART" = "audit_log_default" ]; then
  pass "next-week partition opencg.$NEXT_WEEK_PART has cloned trigger (current week in audit_log_default; DELETE check skipped)"
else
  if OUT="$(psql_value "BEGIN; DELETE FROM opencg.audit_log WHERE correlation_id = 'smoke-$RUN_ID'; ROLLBACK;" 2>&1)"; then
    fail "audit_log partition $AUDIT_ROW_PART allowed DELETE of smoke-$RUN_ID"
  fi
  grep -q 'audit_log: DELETE forbidden' <<<"$OUT" \
    || fail "unexpected error deleting smoke-$RUN_ID from $AUDIT_ROW_PART: $OUT"
  pass "weekly partition opencg.$NEXT_WEEK_PART has cloned trigger; DELETE rejected on $AUDIT_ROW_PART"
fi

say "Answer sandbox: one question against the chat stub"
SANDBOX_TRACE="$(acurl -fsS -N -X POST "$PIPELINE_URL/sandbox/chat" \
  -H 'content-type: application/json' \
  -d '{"question":"What is the amber-context protocol?"}')" \
  || fail "POST /sandbox/chat failed"
SANDBOX_AUDIT="$(printf '%s' "$SANDBOX_TRACE" | python3 -c '
import json, sys
events = []
for chunk in sys.stdin.read().split("\n\n"):
    if chunk.strip():
        fields = dict(line.split(": ", 1) for line in chunk.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
names = [name for name, _ in events]
assert names[0] == "start" and names[-1] == "answer", names
answer = events[-1][1]
cited = {c["label"]: c for c in answer["citations"]}
assert "F1" in cited, answer
results = [data for name, data in events if name == "tool_result" and data["outcome"] == "ok"]
f1 = [f for r in results for f in r["fragments"] if f["label"] == "F1"]
assert f1 and f1[0]["entity_id"] == cited["F1"]["entity_id"], (f1, cited)
# Retrieval explains itself in the trace, by fragment label; the smoke corpus may link no concepts.
explanation = results[0]["explanation"]
assert explanation, results[0]
assert [f["label"] for f in explanation["fragments"]] == [f["label"] for f in results[0]["fragments"]]
assert explanation["fragments"][0]["final_rank"] == 1, explanation
assert explanation["funnel"]["returned"] == len(results[0]["fragments"]), explanation
assert "explanation" not in results[0]["content"] and "funnel" not in results[0]["content"]
graph = [data for name, data in events if name == "graph_context"]
assert graph, names
assert set(graph[0]) >= {"nodes", "edges", "omitted_nodes", "omitted_edges"}, graph[0]
assert not any(n["role"] == "retrieval" for n in graph[0]["nodes"]), graph[0]
assert names.index("graph_context") == names.index("tool_result") + 1, names
print(results[0]["audit_id"], events[0][1]["correlation_id"])
')" || fail "sandbox trace did not end in an answer whose F1 resolves, with an explanation and a graph_context event"
read -r SANDBOX_AUDIT_ID SANDBOX_CID <<<"$SANDBOX_AUDIT"
acurl -fsS "$PIPELINE_URL/audit/$SANDBOX_AUDIT_ID" | python3 -c '
import json, sys
row = json.load(sys.stdin)
assert row["tool"] == "sandbox", row["tool"]
assert row["correlation_id"] == sys.argv[1], (row["correlation_id"], sys.argv[1])
' "$SANDBOX_CID" || fail "sandbox retrieval audit row missing or not tagged tool=sandbox"
pass "sandbox answered citing [F1] with an explained retrieval and a graph_context event; its retrieval is audited with tool=sandbox ($SANDBOX_CID)"

say "Agent sandbox: one scripted run against the chat stub"
AGENT_TRACE="$(acurl -fsS -N -X POST "$PIPELINE_URL/sandbox/agent" \
  -H 'content-type: application/json' \
  -d '{"goal":"What is the amber-context protocol?","input":"Smoke input: not stored."}')" \
  || fail "POST /sandbox/agent failed"
AGENT_RUN="$(printf '%s' "$AGENT_TRACE" | python3 -c '
import json, sys
events = []
for chunk in sys.stdin.read().split("\n\n"):
    if chunk.strip():
        fields = dict(line.split(": ", 1) for line in chunk.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
names = [name for name, _ in events]
start = events[0][1]
assert names[0] == "start" and names[-1] == "report", names
assert start["mode"] == "agent" and start["agent_limits"]["max_tool_calls"] >= 1, start
# The plan comes before the first tool call; every step has its intent and a tool result.
assert "plan" in names and names.index("plan") < names.index("tool_call"), names
plan = [data for name, data in events if name == "plan"][0]
assert plan["revision"] == 0 and plan["steps"], plan
steps = [data for name, data in events if name == "step"]
assert len(steps) == 3 and all(s["intent"] for s in steps), steps
assert [s["tool"] for s in steps] == ["lookup_graph", "retrieve_for_context", "simulate_action"], steps
assert not any(s["over_budget"] for s in steps), steps
# The simulated action is recorded for its downstream agent and executes nothing.
assert [(s["simulated"], s["agent"]) for s in steps] == [
    (False, None), (False, None), (True, "smoke-agent")], steps
simulated = [d for n, d in events if n == "tool_result" and d["tool"] == "simulate_action"]
assert simulated and simulated[0]["content"].startswith("Simulated, not executed"), simulated
assert simulated[0]["audit_id"] is None, simulated
graph = [data for name, data in events if name == "graph_context"]
assert graph and all("path" in g for g in graph), names
report = events[-1][1]
assert report["outcome"] == "done" and report["unknown_citations"] == [], report
cited = {c["label"]: c for c in report["citations"]}
results = [data for name, data in events if name == "tool_result" and data["outcome"] == "ok"]
f1 = [f for r in results for f in r["fragments"] if f["label"] == "F1"]
assert "F1" in cited and f1 and cited["F1"]["target_id"] == f1[0]["entity_id"], (cited, f1)
item = report["work_items"][0]
assert (item["id"], item["agent"], item["context"]) == ("w1", "smoke-agent", ["F1"]), report
assert not report["unknown_citations"], report
print(start["correlation_id"], len([r for r in results if r["tool"] == "retrieve_for_context"]))
')" || fail "agent trace did not end in a report whose F1 resolves, with its plan and steps"
read -r AGENT_CID AGENT_RETRIEVALS <<<"$AGENT_RUN"
acurl -fsS "$PIPELINE_URL/audit/search?correlation_id=$AGENT_CID&tool=sandbox-agent&limit=20" | python3 -c '
import json, sys
items = json.load(sys.stdin)["items"]
assert items, "no sandbox-agent audit row for the run"
assert all(i["tool"] == "sandbox-agent" and i["correlation_id"] == sys.argv[1] for i in items), items
# The input is data: it appears in no audit row.
assert "Smoke input" not in json.dumps(items), items
# One audit row per real openCG call: the simulated action wrote none.
assert len(items) == int(sys.argv[2]), (len(items), sys.argv[2])
' "$AGENT_CID" "$AGENT_RETRIEVALS" || fail "agent audit rows missing, not tagged tool=sandbox-agent, or not under one correlation ID"
pass "agent planned, stepped, simulated one action and reported a work item citing [F1]; its retrieval is audited with tool=sandbox-agent ($AGENT_CID)"

say "Model choice: the catalogue lists two models, and both routes run the non-default one"
MODEL_LIST="$(acurl -fsS "$PIPELINE_URL/sandbox/models")" || fail "GET /sandbox/models failed"
printf '%s' "$MODEL_LIST" | python3 -c '
import json, sys
models = json.load(sys.stdin)
assert [m["id"] for m in models] == ["smoke_chat", "smoke_alt"], models
assert [m["default"] for m in models] == [True, False], models
assert all(m["available"] for m in models), models
assert not any("base_url" in m or "api_key" in m for m in models), models
' || fail "/sandbox/models did not list smoke_chat (default) then smoke_alt, both available, without secrets"
ALT_CHAT_TRACE="$(acurl -fsS -N -X POST "$PIPELINE_URL/sandbox/chat" \
  -H 'content-type: application/json' \
  -d '{"question":"What is the amber-context protocol?","model":"smoke_alt"}')" \
  || fail "POST /sandbox/chat with model smoke_alt failed"
ALT_AGENT_TRACE="$(acurl -fsS -N -X POST "$PIPELINE_URL/sandbox/agent" \
  -H 'content-type: application/json' \
  -d '{"goal":"What is the amber-context protocol?","model":"smoke_alt"}')" \
  || fail "POST /sandbox/agent with model smoke_alt failed"
for TRACE in "$ALT_CHAT_TRACE" "$ALT_AGENT_TRACE"; do
  printf '%s' "$TRACE" | python3 -c '
import json, sys
chunks = [c for c in sys.stdin.read().split("\n\n") if c.strip()]
first = dict(line.split(": ", 1) for line in chunks[0].splitlines())
assert first["event"] == "start", first
start = json.loads(first["data"])
assert (start["id"], start["label"], start["model"]) == ("smoke_alt", "Smoke chat (alt)", "smoke-chat-alt"), start
' || fail "start event did not carry the chosen model (smoke_alt)"
done
acurl -sS -o /dev/null -w '%{http_code}' -X POST "$PIPELINE_URL/sandbox/chat" \
  -H 'content-type: application/json' \
  -d '{"question":"q","model":"no_such_model"}' | grep -qx 422 \
  || fail "an unknown model was not refused with 422"
ALT_STUB="$("${COMPOSE[@]}" exec -T smoke-chat python -c \
  "import json,urllib.request; print(json.load(urllib.request.urlopen('http://localhost:11434/stats'))['by_model'].get('smoke-chat-alt', 0))")"
[ "$ALT_STUB" -ge 2 ] || fail "the chat stub saw $ALT_STUB requests for smoke-chat-alt; expected at least 2"
ALT_TOKENS="$(curl -fsS "$PIPELINE_URL/metrics" | metrics_sum opencg_tokens_total 'stage="sandbox_answer"' 'model="smoke-chat-alt"')"
python3 -c 'import sys; sys.exit(0 if float(sys.argv[1]) > 0 else 1)' "$ALT_TOKENS" \
  || fail "opencg_tokens_total has no model=\"smoke-chat-alt\" series for the sandbox"
pass "chat and agent ran on smoke_alt (start event, stub requests, tokens labelled smoke-chat-alt=$ALT_TOKENS); an unknown model is refused with 422"

say "Audit search finds the current-run row; a legal hold is placed, recorded and permanent"
SEARCH_ID="$(acurl -fsS "$PIPELINE_URL/audit/search?correlation_id=smoke-$RUN_ID&tool=retrieve_for_context&limit=5" | python3 -c '
import json, sys
payload = json.load(sys.stdin)
items = payload["items"]
assert items, f"audit search found no row for {sys.argv[1]}"
row = items[0]
assert all(i["correlation_id"] == sys.argv[1] for i in items), items
assert row["query"] == sys.argv[2], row
assert row["final_entity_ids"] and row["legal_hold"] is False, row
# Audit columns only: no document text, title or snippet.
fields = {
    "id", "created_at", "correlation_id", "tenant", "principal", "roles", "tool", "query",
    "candidate_ids", "final_entity_ids", "final_context_hash", "tokens_in", "tokens_out",
    "latency_ms", "outcome", "error_code", "estimated_cost_usd", "usage_by_provider",
    "auth_method", "legal_hold",
}
assert all(set(i) == fields for i in items), sorted(set(row) ^ fields)
print(row["id"])
' "smoke-$RUN_ID" "amber-context protocol $RUN_TOKEN")" || fail "audit search did not return the current-run row with its query"
# The smoke row stays held for good: the trigger refuses to clear a hold.
hold_changed() {
  acurl -fsS -X POST "$PIPELINE_URL/audit/$SEARCH_ID/legal-hold" \
    | python3 -c 'import json, sys; r = json.load(sys.stdin); assert r["legal_hold"] is True, r; print(r["changed"])'
}
[ "$(hold_changed)" = True ] || fail "first legal hold on audit row $SEARCH_ID did not report changed"
[ "$(hold_changed)" = False ] || fail "second legal hold on audit row $SEARCH_ID reported a change"
[ "$(psql_value "SELECT legal_hold FROM opencg.audit_log WHERE id = $SEARCH_ID")" = t ] \
  || fail "audit row $SEARCH_ID is not held in Postgres"
HOLD_ROWS="$(psql_value "
  SELECT count(*) FROM opencg.access_audit_log
  WHERE action = 'audit.legal_hold' AND resource = '$SEARCH_ID' AND decision = 'allow'
")"
[ "${HOLD_ROWS:-0}" -eq 2 ] || fail "want 2 access_audit_log allow rows for the holds on $SEARCH_ID, got ${HOLD_ROWS:-0}"
if OUT="$(psql_value "BEGIN; UPDATE opencg.audit_log SET legal_hold = FALSE WHERE id = $SEARCH_ID; ROLLBACK;" 2>&1)"; then
  fail "audit_log let legal_hold be cleared on $SEARCH_ID"
fi
grep -q 'cannot clear legal_hold' <<<"$OUT" || fail "unexpected error clearing legal_hold: $OUT"
if oidc; then
  HOLD_BY_SMOKE="$(psql_value "
    SELECT count(*) FROM opencg.access_audit_log
    WHERE action = 'audit.legal_hold' AND resource = '$SEARCH_ID' AND decision = 'allow'
      AND principal = '$SMOKE_PRINCIPAL'
  ")"
  [ "${HOLD_BY_SMOKE:-0}" -eq 2 ] \
    || fail "want 2 legal hold allow rows for $SEARCH_ID by $SMOKE_PRINCIPAL, got ${HOLD_BY_SMOKE:-0}"
  for route in "GET /audit/search" "POST /audit/$SEARCH_ID/legal-hold"; do
    CODE="$(acurl_as opencg-smoke-reader -s -o /dev/null -w '%{http_code}' -X "${route%% *}" "$PIPELINE_URL${route#* }")"
    [ "$CODE" = 403 ] || fail "reader $route returned $CODE (want 403)"
  done
  pass "audit search found row $SEARCH_ID; hold placed once and recorded twice; clearing refused; reader got 403 on both routes"
else
  pass "audit search found row $SEARCH_ID; hold placed once and recorded twice; clearing refused"
  skip_auth "reader 403 on audit search and legal hold"
fi

say "Replay the current-run retrieval and verify both audit logs"
REPLAY_URL="$PIPELINE_URL/audit/$SEARCH_ID/replay"
for mode in reconstruct rerun; do
  case "$mode" in
    reconstruct) expected=verified ;;
    rerun) expected=same ;;
  esac
  replay_cid="smoke-$RUN_ID-$mode"
  REPLAY_ID="$(acurl -fsS -X POST "$REPLAY_URL" \
    -H 'content-type: application/json' -H "x-correlation-id: $replay_cid" \
    -d "{\"mode\":\"$mode\"}" | python3 -c '
import json, sys

row = json.load(sys.stdin)
assert row["audit_id"] == int(sys.argv[1]), row["audit_id"]
assert row["mode"] == sys.argv[2], row["mode"]
assert row["outcome"] == sys.argv[3], row["outcome"]
assert any(
    (fragment.get("source_uri") or "").startswith(sys.argv[4]) and fragment.get("text")
    for fragment in row["fragments"]
), "replay did not return the current fixture text and source"
assert isinstance(row["replay_id"], int) and row["replay_id"] > 0
print(row["replay_id"])
' "$SEARCH_ID" "$mode" "$expected" "$SOURCE_PREFIX")" || fail "$mode replay did not return $expected"
  REPLAY_ROWS="$(psql_value "
    SELECT count(*) FROM opencg.audit_replay_log r
    JOIN opencg.access_audit_log a USING (correlation_id, tenant)
    WHERE r.id = $REPLAY_ID AND r.audit_id = $SEARCH_ID
      AND r.mode = '$mode' AND r.outcome = '$expected'
      AND a.action = 'audit.replay' AND a.resource = '$SEARCH_ID' AND a.decision = 'allow'
  ")"
  [ "$REPLAY_ROWS" = 1 ] || fail "$mode replay $REPLAY_ID did not write both audit rows"
done
if oidc; then
  CODE="$(acurl_as opencg-smoke-reader -s -o /dev/null -w '%{http_code}' -X POST "$REPLAY_URL")"
  [ "$CODE" = 403 ] || fail "reader audit replay returned $CODE (want 403)"
else
  skip_auth "reader 403 on audit replay"
fi
acurl -fsS "$PIPELINE_URL/audit/$SEARCH_ID" | python3 -c '
import json, sys

row = json.load(sys.stdin)
assert row["id"] == int(sys.argv[1]), "audit detail returned the wrong row"
assert "fragment_provenance" not in row, "audit detail exposed private provenance"
' "$SEARCH_ID" || fail "audit detail exposed private provenance or returned the wrong row"
pass "historical context verified; rerun matched; both modes audited"

say "Replay tables reject TRUNCATE"
for table in context_text audit_replay_log; do
  if OUT="$(psql_value "BEGIN; TRUNCATE opencg.$table; ROLLBACK;" 2>&1)"; then
    fail "$table accepted TRUNCATE"
  fi
  grep -q "$table: TRUNCATE forbidden" <<<"$OUT" || fail "unexpected TRUNCATE error: $OUT"
done
pass "replay tables are protected from TRUNCATE"

# usage_feedback is append-only, so the smoke's rows stay; they are the ones with
# this run's correlation ID, and one rater never passes the usage score's rater floor.
say "Usage feedback: a rating binds to the rater's own retrieval and its returned fragments"
FEEDBACK_CID="smoke-$RUN_ID-feedback"
FEEDBACK_NOTE="smoke feedback note $RUN_ID"
# top_k 1 with entitlement backfill overfetches, so the audit row also holds dropped candidates.
FEEDBACK_RESP="$(acurl -fsS -X POST "$PIPELINE_URL/retrieve" -H 'content-type: application/json' -d "{
    \"correlation_id\": \"$FEEDBACK_CID\",
    \"identity\": {\"principal\":\"local-dev\",\"roles\":[\"admin\",\"reader\"],\"tenant\":\"default\"},
    \"tool\": \"retrieve_for_context\",
    \"query\": \"amber-context protocol $RUN_TOKEN\",
    \"top_k\": 1,
    \"token_budget\": 2000
  }")" || fail "retrieve for $FEEDBACK_CID failed"
RATED_ID="$(printf '%s' "$FEEDBACK_RESP" | python3 -c '
import json, sys
print(json.load(sys.stdin)["fragments"][0]["entity_id"])
')" || fail "retrieve for $FEEDBACK_CID returned no fragment to rate"
FEEDBACK_AUDIT_ID="$(psql_value "
  SELECT max(id) FROM opencg.audit_log WHERE correlation_id = '$FEEDBACK_CID' AND outcome = 'ok'
")"
[ -n "$FEEDBACK_AUDIT_ID" ] || fail "no ok audit_log row for $FEEDBACK_CID"
DROPPED_ID="$(psql_value "
  SELECT d->>'entity_id'
  FROM opencg.audit_log a, jsonb_array_elements(a.candidate_decisions) d
  WHERE a.id = $FEEDBACK_AUDIT_ID AND d->>'decision' IN ('drop', 'deny')
    AND NOT (d->>'entity_id' = ANY(a.final_entity_ids::text[]))
  LIMIT 1
")"
[ -n "$DROPPED_ID" ] || fail "audit_log row $FEEDBACK_AUDIT_ID records no dropped or denied candidate"
# feedback_post CLIENT PRINCIPAL ENTITY_ID: rate ENTITY_ID under FEEDBACK_CID; prints
# the status and the error code, or the rated entity IDs on success. PRINCIPAL is
# the body identity, which only none mode honours.
feedback_post() {
  local body code
  body="$(mktemp)"
  code="$(acurl_as "$1" -s -o "$body" -w '%{http_code}' -X POST "$PIPELINE_URL/feedback" \
    -H 'content-type: application/json' -d "{
      \"correlation_id\": \"$FEEDBACK_CID\",
      \"identity\": {\"principal\":\"$2\",\"roles\":[\"reader\"],\"tenant\":\"default\"},
      \"rating\": \"useful\",
      \"entity_ids\": [\"$3\"],
      \"notes\": \"$FEEDBACK_NOTE\",
      \"channel\": \"api\"
    }")"
  printf '%s %s\n' "$code" "$(python3 -c '
import json, sys
body = json.load(open(sys.argv[1]))
detail = body.get("detail")
print(detail.get("code") if isinstance(detail, dict) else ",".join(body.get("rated_entity_ids", [])))
' "$body" 2>/dev/null || true)"
  rm -f "$body"
}
OWN="$(feedback_post opencg-smoke local-dev "$RATED_ID")"
[ "$OWN" = "200 $RATED_ID" ] || fail "rating own fragment $RATED_ID returned '$OWN' (want '200 $RATED_ID')"
if oidc; then
  RATER="$SMOKE_PRINCIPAL"
  OTHER="$(feedback_post opencg-smoke-reader local-dev "$RATED_ID")"
  OTHER_NAME="$READER_PRINCIPAL"
else
  RATER="local-dev"
  OTHER="$(feedback_post opencg-smoke "smoke-other-$RUN_ID" "$RATED_ID")"
  OTHER_NAME="body principal smoke-other-$RUN_ID"
fi
[ "$OTHER" = "404 retrieval_not_found" ] \
  || fail "$OTHER_NAME rating $FEEDBACK_CID returned '$OTHER' (want '404 retrieval_not_found')"
DROPPED="$(feedback_post opencg-smoke local-dev "$DROPPED_ID")"
[ "$DROPPED" = "422 entity_not_in_retrieval" ] \
  || fail "rating dropped candidate $DROPPED_ID returned '$DROPPED' (want '422 entity_not_in_retrieval')"
FEEDBACK_ROWS="$(psql_value "
  SELECT count(*) || ' ' || count(*) FILTER (
    WHERE principal = '$RATER' AND entity_id = '$RATED_ID' AND audit_id = $FEEDBACK_AUDIT_ID
      AND rating = 'useful' AND channel = 'api')
  FROM opencg.usage_feedback WHERE correlation_id = '$FEEDBACK_CID'
")"
[ "$FEEDBACK_ROWS" = "1 1" ] \
  || fail "usage_feedback for $FEEDBACK_CID holds '$FEEDBACK_ROWS' (want '1 1': one row, by $RATER on $RATED_ID)"
acurl -fsS "$PIPELINE_URL/audit/$FEEDBACK_AUDIT_ID" | python3 -c '
import json, sys
text = sys.stdin.read()
row = json.loads(text)
assert row["id"] == int(sys.argv[2]), "audit detail returned the wrong row"
assert sys.argv[1] not in text and not {"rating", "notes"} & set(row), "audit detail holds the feedback"
' "$FEEDBACK_NOTE" "$FEEDBACK_AUDIT_ID" || fail "GET /audit/$FEEDBACK_AUDIT_ID returned the rating or its note"
for statement in \
  "UPDATE opencg.usage_feedback SET rating = 'not_useful' WHERE correlation_id = '$FEEDBACK_CID'" \
  "DELETE FROM opencg.usage_feedback WHERE correlation_id = '$FEEDBACK_CID'"; do
  if OUT="$(psql_value "BEGIN; $statement; ROLLBACK;" 2>&1)"; then
    fail "usage_feedback accepted: $statement"
  fi
  grep -q 'usage_feedback is append-only' <<<"$OUT" || fail "unexpected error for '$statement': $OUT"
done
for _ in 1 2; do
  "${COMPOSE[@]}" exec -T postgres \
    sh -c 'psql -v ON_ERROR_STOP=1 --no-psqlrc -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    <"$ROOT/infra/postgres/init/160_usage_feedback.sql" >/dev/null \
    || fail "re-applying 160_usage_feedback.sql failed"
done
KEPT="$(psql_value "
  SELECT count(*) FROM opencg.usage_feedback WHERE correlation_id = '$FEEDBACK_CID' AND rating = 'useful'
")"
[ "$KEPT" = 1 ] || fail "after re-applying 160 usage_feedback holds $KEPT useful rows for $FEEDBACK_CID (want 1)"
pass "own fragment rated (200); $OTHER_NAME got 404; dropped candidate $DROPPED_ID got 422; one row written, absent from the audit detail; UPDATE and DELETE refused; 160 applied twice"

say "Vector search current-run fixture"
VS="$(acurl -fsS -X POST "$PIPELINE_URL/search/vector" \
  -H 'content-type: application/json' \
  -d "{\"query\":\"amber-context protocol $RUN_TOKEN\",\"top_k\":20}")"
printf '%s' "$VS" | python3 -c '
import json, sys
payload = json.load(sys.stdin)
prefix = sys.argv[1]
run_hits = [item for item in payload["hits"] if item["source_uri"].startswith(prefix)]
assert run_hits, payload
for item in run_hits:
    assert isinstance(item["parent_entity_id"], str) and isinstance(item["chunk_index"], int), item
' "$SOURCE_PREFIX"
pass "vector search returned a current-run hit, naming its document and passage"

say "Vector projection: the map holds the list's hits, in range"
PROJ_START="$(python3 -c 'import time; print(time.time())')"
VP="$(acurl -fsS -X POST "$PIPELINE_URL/search/vector/projection" \
  -H 'content-type: application/json' \
  -d "{\"query\":\"amber-context protocol $RUN_TOKEN\",\"top_k\":20}")"
PROJ_MS="$(python3 -c 'import sys, time; print(int((time.time() - float(sys.argv[1])) * 1000))' "$PROJ_START")"
printf '%s\n%s' "$VS" "$VP" | python3 -c '
import json, sys
list_hits = json.loads(sys.stdin.readline())["hits"]
proj = json.loads(sys.stdin.read())
assert proj["method"] in ("umap", "pca", "none"), proj["method"]
assert [p["entity_id"] for p in proj["points"]] == [h["entity_id"] for h in list_hits], "map and list disagree"
coords = [proj["query_point"]["x"], proj["query_point"]["y"]]
coords += [c for p in proj["points"] for c in (p["x"], p["y"])]
assert all(-1 <= c <= 1 for c in coords), "coordinates out of range"
'
pass "projection of the same query matched /search/vector (${PROJ_MS} ms, ${#VP} bytes)"

# Supersession (add-supersession-aware-retrieval): fee-schedule-v1.md declares
# superseded_by, fee-schedule.md declares supersedes. Earlier runs' copies live in
# other repositories, so they never link to this run's.
ingest_versions_copy() {
  fixture_create "$VERSIONS_RUN_ID" stub
  fixture_add_versions "$VERSIONS_RUN_ID" "$VERSIONS_PHRASE"
  fixture_ingest "$VERSIONS_RUN_ID" stub
}
run_timed "Ingest a two-version fixture copy" "$SMOKE_INGEST_TIMEOUT_SECONDS" ingest_versions_copy

say "Supersession: the superseded version is left out, and ranked last on request"
versions_retrieve() {
  acurl -fsS -X POST "$PIPELINE_URL/retrieve" -H 'content-type: application/json' -d "{
      \"correlation_id\": \"$1\",
      \"identity\": {\"principal\":\"local-dev\",\"roles\":[\"reader\"],\"tenant\":\"default\"},
      \"tool\": \"retrieve_for_context\",
      \"query\": \"$VERSIONS_PHRASE returned-item fee\",
      \"top_k\": 10,
      \"token_budget\": 4000,
      \"include_superseded\": $2
    }"
}
CURRENT="$(versions_retrieve "smoke-$RUN_ID-versions" false)" || fail "supersession retrieve failed"
printf '%s' "$CURRENT" | python3 -c '
import json, sys
frags = json.load(sys.stdin)["fragments"]
prefix = sys.argv[1]
old = [f for f in frags if f["source_uri"].startswith(prefix + "fee-schedule-v1.md")]
new = [f for f in frags if f["source_uri"].startswith(prefix + "fee-schedule.md")]
assert not old, f"superseded version returned: {old}"
assert new, "current version not returned"
v = new[0].get("version") or {}
assert v.get("status") == "current" and v.get("supersedes") == ["smoke-fee-schedule-v1"], v
' "$VERSIONS_PREFIX" || fail "the superseded version was not left out"
SUPERSEDED_DROPS="$(psql_value "
  SELECT count(*) FROM opencg.audit_log a, jsonb_array_elements(a.candidate_decisions) d
  WHERE a.correlation_id = 'smoke-$RUN_ID-versions' AND d->>'reason' = 'superseded'
")"
[ "${SUPERSEDED_DROPS:-0}" -ge 1 ] \
  || fail "audit_log for smoke-$RUN_ID-versions records no superseded drop"
HISTORY="$(versions_retrieve "smoke-$RUN_ID-history" true)" || fail "history retrieve failed"
printf '%s' "$HISTORY" | python3 -c '
import json, sys
frags = json.load(sys.stdin)["fragments"]
prefix = sys.argv[1]
old = [i for i, f in enumerate(frags) if f["source_uri"].startswith(prefix + "fee-schedule-v1.md")]
new = [i for i, f in enumerate(frags) if f["source_uri"].startswith(prefix + "fee-schedule.md")]
assert old and new, "expected both versions, got %s" % [f["source_uri"] for f in frags]
assert min(old) > max(new), "superseded version ranked above its replacement"
assert all(frags[i]["version"]["status"] == "superseded" for i in old)
' "$VERSIONS_PREFIX" || fail "include_superseded did not rank the old version last"
pass "superseded version left out ($SUPERSEDED_DROPS audited drops), and ranked last on request"

if oidc; then
  ingest_legal_copy() {
    fixture_create "$LEGAL_RUN_ID" stub
    fixture_add_phrase "$LEGAL_RUN_ID"
    fixture_ingest "$LEGAL_RUN_ID" stub confidential:legal
  }
  run_timed "Ingest a confidential:legal fixture copy" "$SMOKE_INGEST_TIMEOUT_SECONDS" ingest_legal_copy
  LEGAL_IDS="$(psql_value "
    SELECT string_agg(entity_id::text, ' ')
    FROM opencg.entity
    WHERE source_uri LIKE '${LEGAL_PREFIX}%'
      AND classification = 'confidential:legal'
  ")"
  [ -n "$LEGAL_IDS" ] || fail "the confidential:legal copy produced no entities under $LEGAL_PREFIX"
  # Qdrant payloads carry the document's source_uri (chunks add no fragment there).
  LEGAL_URI="$(psql_value "
    SELECT source_uri FROM opencg.entity
    WHERE source_uri LIKE '${LEGAL_PREFIX}%README.md' AND parent_entity_id IS NULL
    LIMIT 1
  ")"

  say "Entitlement: opencg-smoke (no legal role) does not get the confidential:legal copy"
  legal_retrieve() {
    acurl_as "$1" -fsS -X POST "$PIPELINE_URL/retrieve" -H 'content-type: application/json' -d "{
      \"correlation_id\": \"$2\",
      \"identity\": {\"principal\":\"local-dev\",\"roles\":[\"admin\",\"reader\",\"legal\"],\"tenant\":\"default\"},
      \"tool\": \"retrieve_for_context\",
      \"query\": \"$LEGAL_TOKEN privileged legal matter settlement terms\",
      \"top_k\": 10,
      \"token_budget\": 4000
    }"
  }
  DENIED="$(legal_retrieve opencg-smoke "smoke-$RUN_ID-legal-deny")" || fail "retrieve as opencg-smoke failed"
  printf '%s' "$DENIED" | python3 -c '
import json, sys
prefix = sys.argv[1]
leaked = [f["entity_id"] for f in json.load(sys.stdin)["fragments"] if f["source_uri"].startswith(prefix)]
assert not leaked, f"confidential:legal fragments returned to opencg-smoke: {leaked}"
' "$LEGAL_PREFIX" || fail "opencg-smoke received confidential:legal content"
  DENY_DECISIONS="$(psql_value "
    SELECT count(*)
    FROM opencg.audit_log a, jsonb_array_elements(a.candidate_decisions) d
    WHERE a.correlation_id = 'smoke-$RUN_ID-legal-deny'
      AND d->>'decision' = 'deny'
      AND d->>'reason' = 'classification_restricted'
      AND d->>'policy_package' = 'opencg.entitlement'
      AND coalesce(d->>'policy_revision', '') <> ''
      AND d->>'entity_id' = ANY(string_to_array('$LEGAL_IDS', ' '))
  ")"
  [ "${DENY_DECISIONS:-0}" -ge 1 ] \
    || fail "audit_log for smoke-$RUN_ID-legal-deny has no deny decision with package + revision for the legal copy"
  VS_DENIED="$(acurl -fsS -X POST "$PIPELINE_URL/search/vector" -H 'content-type: application/json' \
    -d "{\"query\":\"$LEGAL_TOKEN privileged legal matter\",\"top_k\":20,\"filters\":{\"source_uri\":\"$LEGAL_URI\"}}")"
  printf '%s' "$VS_DENIED" | python3 -c '
import json, sys
hits = [h["entity_id"] for h in json.load(sys.stdin)["hits"] if h["source_uri"].startswith(sys.argv[1])]
assert not hits, f"vector search returned confidential:legal hits to opencg-smoke: {hits}"
' "$LEGAL_PREFIX" || fail "opencg-smoke saw confidential:legal hits in /search/vector"
  pass "legal copy excluded from /retrieve ($DENY_DECISIONS deny decision(s) audited with package + revision) and /search/vector"

  # Entitlement before the cut (improve-retrieval-basics D5): the legal copy has the
  # same text, so its chunks rank beside the internal copy's. With backfill,
  # opencg-smoke still gets top_k = 2 allowed fragments, from one policy call over
  # an overfetched candidate list.
  say "Entitlement backfill: opencg-smoke gets top_k allowed fragments"
  BACKFILL="$(acurl_as opencg-smoke -fsS -X POST "$PIPELINE_URL/retrieve" -H 'content-type: application/json' -d "{
      \"correlation_id\": \"smoke-$RUN_ID-backfill\",
      \"identity\": {\"principal\":\"local-dev\",\"roles\":[\"reader\"],\"tenant\":\"default\"},
      \"tool\": \"retrieve_for_context\",
      \"query\": \"$LEGAL_TOKEN privileged legal matter settlement terms\",
      \"top_k\": 2,
      \"token_budget\": 4000
    }")" || fail "backfill retrieve as opencg-smoke failed"
  printf '%s' "$BACKFILL" | python3 -c '
import json, sys
frags = json.load(sys.stdin)["fragments"]
assert len(frags) == 2, f"expected 2 allowed fragments, got {len(frags)}"
assert not any(f["source_uri"].startswith(sys.argv[1]) for f in frags), "legal copy leaked"
' "$LEGAL_PREFIX" || fail "opencg-smoke did not get top_k allowed fragments"
  BACKFILL_CANDIDATES="$(psql_value "
    SELECT cardinality(candidate_ids) FROM opencg.audit_log
    WHERE correlation_id = 'smoke-$RUN_ID-backfill' ORDER BY id DESC LIMIT 1
  ")"
  [ "${BACKFILL_CANDIDATES:-0}" -gt 2 ] \
    || fail "audit_log for smoke-$RUN_ID-backfill shows no overfetch (${BACKFILL_CANDIDATES:-0} candidates for top_k 2)"
  pass "backfill: 2 allowed fragments from $BACKFILL_CANDIDATES candidates"

  say "Entitlement: opencg-smoke-legal gets the confidential:legal copy"
  ALLOWED="$(legal_retrieve opencg-smoke-legal "smoke-$RUN_ID-legal-allow")" || fail "retrieve as opencg-smoke-legal failed"
  printf '%s' "$ALLOWED" | python3 -c '
import json, sys
prefix = sys.argv[1]
got = [f for f in json.load(sys.stdin)["fragments"] if f["source_uri"].startswith(prefix)]
assert got, "opencg-smoke-legal got no confidential:legal fragment"
assert all(f["classification"] == "confidential:legal" for f in got), got
' "$LEGAL_PREFIX" || fail "opencg-smoke-legal did not get the confidential:legal copy from /retrieve"
  VS_ALLOWED="$(acurl_as opencg-smoke-legal -fsS -X POST "$PIPELINE_URL/search/vector" -H 'content-type: application/json' \
    -d "{\"query\":\"$LEGAL_TOKEN privileged legal matter\",\"top_k\":20,\"filters\":{\"source_uri\":\"$LEGAL_URI\"}}")"
  printf '%s' "$VS_ALLOWED" | python3 -c '
import json, sys
assert any(h["source_uri"].startswith(sys.argv[1]) for h in json.load(sys.stdin)["hits"]), "no legal hit"
' "$LEGAL_PREFIX" || fail "opencg-smoke-legal got no confidential:legal hit from /search/vector"
  pass "legal copy returned to opencg-smoke-legal by /retrieve and /search/vector"

  # Declared document links (add-document-links): a link is shown only to a caller
  # entitled to both documents, and never reveals a document the caller can't read.
  ingest_link_fixtures() {
    fixture_new "$LINKS_RUN_ID"
    fixture_put "$LINKS_RUN_ID" method.md "---
id: $METHOD_DOC_ID
refers_to: $SCHEDULE_DOC_ID
---
# Smoke methodology

Smoke run: $LINKS_RUN_ID

The calculation uses the schedule. See [the notes](notes.md)."
    fixture_put "$LINKS_RUN_ID" notes.md "# Smoke notes

Smoke run: $LINKS_RUN_ID"
    fixture_commit "$LINKS_RUN_ID"
    fixture_new "$LINKS_LEGAL_RUN_ID"
    fixture_put "$LINKS_LEGAL_RUN_ID" schedule.md "---
id: $SCHEDULE_DOC_ID
related: [$METHOD_DOC_ID]
---
# Smoke schedule

Smoke run: $LINKS_LEGAL_RUN_ID"
    fixture_commit "$LINKS_LEGAL_RUN_ID"
    fixture_ingest "$LINKS_RUN_ID" stub internal
    fixture_ingest "$LINKS_LEGAL_RUN_ID" stub confidential:legal
  }
  run_timed "Ingest the document-link fixtures" "$SMOKE_INGEST_TIMEOUT_SECONDS" ingest_link_fixtures
  lookup_as() {
    acurl_as "$1" -fsS -G "$PIPELINE_URL/graph/lookup" --data-urlencode "q=$2"
  }
  LINKS_PREFIX="$(fixture_prefix "$LINKS_RUN_ID")"
  LINKS_LEGAL_PREFIX="$(fixture_prefix "$LINKS_LEGAL_RUN_ID")"

  say "Document links: opencg-smoke sees the internal link and not the confidential one"
  READER_LOOKUP="$(lookup_as opencg-smoke "$METHOD_DOC_ID")" || fail "lookup as opencg-smoke failed"
  printf '%s' "$READER_LOOKUP" | python3 -c '
import json, sys
raw = sys.stdin.read()
body = json.loads(raw)
prefix, legal_prefix, schedule_id = sys.argv[1:4]
[doc] = body["documents"]
assert doc["source_uri"] == prefix + "method.md", doc
links = [(l["direction"], l["type"], l["document"]["source_uri"]) for l in doc["links"]]
assert links == [("outgoing", "links_to", prefix + "notes.md")], links
assert legal_prefix not in raw and schedule_id not in raw, raw
assert "classification" not in raw, raw
' "$LINKS_PREFIX" "$LINKS_LEGAL_PREFIX" "$SCHEDULE_DOC_ID" \
    || fail "opencg-smoke saw the confidential link, or missed the internal one"
  HIDDEN_LOOKUP="$(lookup_as opencg-smoke "$SCHEDULE_DOC_ID")" || fail "lookup of the hidden id failed"
  MISSING_LOOKUP="$(lookup_as opencg-smoke "smoke-no-such-$RUN_ID")" || fail "lookup of a missing id failed"
  [ "$HIDDEN_LOOKUP" = "$MISSING_LOOKUP" ] && [ "$HIDDEN_LOOKUP" = '{"concepts":[],"documents":[]}' ] \
    || fail "a confidential document's id is distinguishable from a missing one: $HIDDEN_LOOKUP"
  pass "reader lookup shows only the internal link; the confidential id looks missing"

  say "Document links: opencg-smoke-legal sees both, in both directions"
  LEGAL_LOOKUP="$(lookup_as opencg-smoke-legal "$METHOD_DOC_ID")" || fail "lookup as opencg-smoke-legal failed"
  printf '%s' "$LEGAL_LOOKUP" | python3 -c '
import json, sys
prefix, legal_prefix = sys.argv[1:3]
[doc] = json.load(sys.stdin)["documents"]
links = sorted((l["direction"], l["type"], l["document"]["source_uri"]) for l in doc["links"])
assert links == sorted([
    ("outgoing", "links_to", prefix + "notes.md"),
    ("outgoing", "refers_to", legal_prefix + "schedule.md"),
    ("incoming", "related_to", legal_prefix + "schedule.md"),
]), links
' "$LINKS_PREFIX" "$LINKS_LEGAL_PREFIX" || fail "opencg-smoke-legal did not see the declared links"
  pass "legal persona sees refers_to, related_to and links_to"

  say "Document links: MCP opencg/lookup_graph forwards the caller"
  MCP_LOOKUP="$(mcp_tool_call "$MCP_URL/mcp" opencg/lookup_graph "{\"query\": \"$METHOD_DOC_ID\"}")" \
    || fail "MCP opencg/lookup_graph failed"
  [ "$(printf '%s' "$MCP_LOOKUP" | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin), sort_keys=True))')" \
    = "$(printf '%s' "$READER_LOOKUP" | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin), sort_keys=True))')" ] \
    || fail "MCP lookup_graph did not return the pipeline's response for opencg-smoke"
  pass "MCP lookup_graph returned opencg-smoke's own lookup"

  say "Document links: additions are audited in the append-only graph audit log"
  METHOD_ENTITY="$(psql_value "SELECT entity_id FROM opencg.entity WHERE source_uri = '${LINKS_PREFIX}method.md'")"
  LINK_AUDITS="$(psql_value "
    SELECT count(*) FROM opencg.graph_audit_log
    WHERE target_kind = 'document_link' AND to_state = 'confirmed'
      AND after->>'source_entity_id' = '$METHOD_ENTITY'
  ")"
  [ "${LINK_AUDITS:-0}" -eq 2 ] || fail "expected 2 document_link audit rows for method.md, got ${LINK_AUDITS:-0}"
  AUDIT_ROW="$(psql_value "
    SELECT id FROM opencg.graph_audit_log
    WHERE target_kind = 'document_link' AND after->>'source_entity_id' = '$METHOD_ENTITY'
    LIMIT 1
  ")"
  if psql_value "UPDATE opencg.graph_audit_log SET reason = 'tampered' WHERE id = $AUDIT_ROW" >/dev/null 2>&1 \
    && [ "$(psql_value "SELECT reason FROM opencg.graph_audit_log WHERE id = $AUDIT_ROW")" = "tampered" ]; then
    fail "a document_link audit row was updated"
  fi
  psql_value "DELETE FROM opencg.graph_audit_log WHERE id = $AUDIT_ROW" >/dev/null 2>&1 || true
  [ "$(psql_value "SELECT count(*) FROM opencg.graph_audit_log WHERE id = $AUDIT_ROW")" = "1" ] \
    || fail "a document_link audit row was deleted"
  pass "2 document_link audit rows written; UPDATE and DELETE refused"

  # Graph communities (add-graph-communities): a community is built from what the
  # caller may see. Two internal concepts joined only through a concept that has
  # confidential:legal sources share a community for the legal persona and not
  # for the reader, and nothing of the confidential concept reaches the reader.
  say "Graph communities: seed an internal pair joined through a confidential concept"
  COMM_INTERNAL_ENTITY="$(psql_value "
    SELECT entity_id FROM opencg.entity
    WHERE source_uri LIKE '${LINKS_PREFIX}%method.md' AND parent_entity_id IS NULL LIMIT 1
  ")"
  COMM_LEGAL_ENTITY="$(psql_value "
    SELECT entity_id FROM opencg.entity
    WHERE source_uri LIKE '${LINKS_LEGAL_PREFIX}%schedule.md' AND parent_entity_id IS NULL LIMIT 1
  ")"
  [ -n "$COMM_INTERNAL_ENTITY" ] && [ -n "$COMM_LEGAL_ENTITY" ] \
    || fail "the document-link fixtures left no entity to hang community concepts on"
  COMM_A="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  COMM_B="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  COMM_L="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  COMM_A_NAME="Smoke community alpha $RUN_ID"
  COMM_B_NAME="Smoke community beta $RUN_ID"
  COMM_L_NAME="Smoke community vault $RUN_ID"
  COMM_VERSION="smoke-communities-$RUN_ID"
  psql_value "
    INSERT INTO opencg.concept (concept_id, tenant, name, dedupe_key, state, confidence, extractor_version, source_entity_id) VALUES
      ('$COMM_A', 'default', '$COMM_A_NAME', lower('$COMM_A_NAME'), 'confirmed', 1, '$COMM_VERSION', '$COMM_INTERNAL_ENTITY'),
      ('$COMM_B', 'default', '$COMM_B_NAME', lower('$COMM_B_NAME'), 'confirmed', 1, '$COMM_VERSION', '$COMM_INTERNAL_ENTITY'),
      ('$COMM_L', 'default', '$COMM_L_NAME', lower('$COMM_L_NAME'), 'confirmed', 1, '$COMM_VERSION', '$COMM_LEGAL_ENTITY');
    INSERT INTO opencg.relationship_edge (edge_id, tenant, type, from_concept_id, to_concept_id, state, confidence, extractor_version)
    SELECT gen_random_uuid(), 'default', 'related_to', f, t, 'confirmed', 1, '$COMM_VERSION'
    FROM (VALUES ('$COMM_A'::uuid, '$COMM_L'::uuid), ('$COMM_L'::uuid, '$COMM_B'::uuid)) AS e(f, t);
    INSERT INTO opencg.concept_source (tenant, concept_id, entity_id, name, extractor_version, entity_content_hash, entity_classification)
    SELECT 'default', v.concept_id, en.entity_id, v.name, '$COMM_VERSION', en.content_hash, en.classification
    FROM (VALUES
      ('$COMM_A'::uuid, '$COMM_INTERNAL_ENTITY'::uuid, '$COMM_A_NAME'),
      ('$COMM_B'::uuid, '$COMM_INTERNAL_ENTITY'::uuid, '$COMM_B_NAME'),
      ('$COMM_L'::uuid, '$COMM_LEGAL_ENTITY'::uuid, '$COMM_L_NAME')
    ) AS v(concept_id, entity_id, name)
    JOIN opencg.entity en ON en.entity_id = v.entity_id;
    INSERT INTO opencg.relationship_evidence (edge_id, entity_id, extractor_version, confidence, entity_content_hash, entity_classification)
    SELECT ed.edge_id, en.entity_id, '$COMM_VERSION', 1, en.content_hash, en.classification
    FROM opencg.relationship_edge ed
    JOIN opencg.entity en ON en.entity_id = '$COMM_LEGAL_ENTITY'
    WHERE ed.extractor_version = '$COMM_VERSION';
  " >/dev/null || fail "could not seed the community fixture concepts"
  COMM_RUN="$("${COMPOSE[@]}" exec -T ingestion uv run python -m opencg_ingestion.cli detect-communities --force)" \
    || fail "detect-communities --force failed"
  pass "detect-communities --force ran over the seeded graph"

  community_of() { # $1 client, $2 concept id
    acurl_as "$1" -fsS "$PIPELINE_URL/graph/concepts/$2/community"
  }

  say "Graph communities: opencg-smoke (reader) sees no confidential member, label or summary"
  READER_COMM_A="$(community_of opencg-smoke "$COMM_A")" || fail "community read as opencg-smoke failed"
  READER_COMM_LIST="$(acurl_as opencg-smoke -fsS "$PIPELINE_URL/graph/communities?limit=100")" \
    || fail "community list as opencg-smoke failed"
  printf '%s\n%s' "$READER_COMM_A" "$READER_COMM_LIST" | python3 -c '
import sys
raw = sys.stdin.read()
vault, vault_id, beta, beta_id = sys.argv[1:5]
assert vault not in raw and vault_id not in raw, "confidential concept reached the reader"
' "$COMM_L_NAME" "$COMM_L" "$COMM_B_NAME" "$COMM_B" \
    || fail "opencg-smoke saw the confidential concept through a community read"
  printf '%s' "$READER_COMM_A" | python3 -c '
import json, sys
community = json.load(sys.stdin)["community"]
beta_id = sys.argv[1]
ids = {n["concept_id"] for n in community["nodes"]} if community else set()
assert beta_id not in ids, "the pair joined only through a confidential concept share a community for the reader"
' "$COMM_B" || fail "the reader got a community joining two concepts only through a confidential one"
  pass "reader: no confidential member, label or summary; the pair shares no community"

  say "Graph communities: opencg-smoke-legal (domain persona) sees the pair in one community"
  LEGAL_COMM_A="$(community_of opencg-smoke-legal "$COMM_A")" || fail "community read as opencg-smoke-legal failed"
  printf '%s' "$LEGAL_COMM_A" | python3 -c '
import json, sys
community = json.load(sys.stdin)["community"]
alpha, beta, vault = sys.argv[1:4]
assert community, "no community for the domain persona"
ids = {n["concept_id"] for n in community["nodes"]}
assert {alpha, beta, vault} <= ids, ids
' "$COMM_A" "$COMM_B" "$COMM_L" || fail "opencg-smoke-legal did not see the pair in one community"
  pass "domain persona: the pair and the confidential concept share a community"

  # Leave no seeded concepts behind, then refresh the run. Edges and concept
  # links reference concepts without ON DELETE CASCADE, so delete those first
  # (any edge touching a fixture concept, whoever wrote it); evidence, sources
  # and community rows cascade.
  psql_value "
    DELETE FROM opencg.relationship_edge
     WHERE from_concept_id IN (SELECT concept_id FROM opencg.concept WHERE extractor_version = '$COMM_VERSION')
        OR to_concept_id IN (SELECT concept_id FROM opencg.concept WHERE extractor_version = '$COMM_VERSION');
    DELETE FROM opencg.concept_link
     WHERE concept_id IN (SELECT concept_id FROM opencg.concept WHERE extractor_version = '$COMM_VERSION');
    DELETE FROM opencg.concept WHERE extractor_version = '$COMM_VERSION';
  " >/dev/null \
    || fail "could not remove the community fixture concepts"
  "${COMPOSE[@]}" exec -T ingestion uv run python -m opencg_ingestion.cli detect-communities --force >/dev/null \
    || fail "detect-communities --force after cleanup failed"

  # Entitled paging (fix-entitled-list-paging): the legal copy is the newest
  # rows, so a per-page filter would leave opencg-smoke short pages. The list
  # filters in Postgres instead: full pages, and a total of visible rows only.
  say "Entitled paging: GET /entities pages and counts visible rows only"
  # $1 client, $2 SQL list of the classifications it may see, $3 1 if it holds legal.
  check_entitled_list() {
    local client="$1" visible_sql="$2" sees_legal="$3" visible page sources hidden_filter
    visible="$(psql_value "
      SELECT count(*) FROM opencg.entity
      WHERE tenant = 'default' AND classification IN ($visible_sql)
    ")"
    page="$(acurl_as "$client" -fsS "$PIPELINE_URL/entities?limit=50")" \
      || fail "GET /entities as $client failed"
    sources="$(acurl_as "$client" -fsS "$PIPELINE_URL/entities/sources")" \
      || fail "GET /entities/sources as $client failed"
    hidden_filter="$(acurl_as "$client" -fsS "$PIPELINE_URL/entities?classification=confidential:legal&limit=50")" \
      || fail "GET /entities?classification=confidential:legal as $client failed"
    python3 -c '
import json, sys
client, visible, sees_legal = sys.argv[1], int(sys.argv[2]), sys.argv[3] == "1"
page, sources, hidden = (json.loads(a) for a in sys.argv[4:7])
items, total, sources_total = page["items"], page["total"], sources["total"]
assert total == visible, f"{client}: total {total} != visible count {visible} in Postgres"
assert len(items) == min(50, visible), f"{client}: short first page ({len(items)} of {min(50, visible)})"
legal = [i["entity_id"] for i in items if i["classification"] == "confidential:legal"]
if sees_legal:
    assert legal, f"{client}: no confidential:legal row on the first page"
    assert hidden["total"] > 0, f"{client}: classification=confidential:legal gave total 0"
else:
    assert not legal, f"{client}: confidential:legal rows listed: {legal}"
    assert hidden == {"items": [], "total": 0, "limit": 50, "offset": 0}, f"{client}: {hidden}"
assert sources_total == total, f"{client}: sources total {sources_total} != list total {total}"
assert sources_total == sum(r["count"] for r in sources["items"]), sources
' "$client" "$visible" "$sees_legal" "$page" "$sources" "$hidden_filter" \
      || fail "entitled paging check failed for $client"
    printf '%s' "$visible"
  }
  SMOKE_VISIBLE="$(check_entitled_list opencg-smoke "'public','internal'" 0)" || exit 1
  LEGAL_VISIBLE="$(check_entitled_list opencg-smoke-legal "'public','internal','confidential:legal'" 1)" || exit 1
  [ "$LEGAL_VISIBLE" -gt "$SMOKE_VISIBLE" ] \
    || fail "opencg-smoke-legal's total ($LEGAL_VISIBLE) is not larger than opencg-smoke's ($SMOKE_VISIBLE)"
  pass "entitled paging: opencg-smoke sees $SMOKE_VISIBLE rows, opencg-smoke-legal $LEGAL_VISIBLE; full pages, sources agree"
else
  skip_auth "confidential:legal copy denied to opencg-smoke and returned to opencg-smoke-legal"
  skip_auth "document links filtered by entitlement for opencg-smoke and opencg-smoke-legal"
  skip_auth "confidential:legal copy denied to opencg-smoke and returned to opencg-smoke-legal"
  skip_auth "entitled paging: GET /entities and /entities/sources count visible rows per caller"
fi

say "Entity descriptions: the Markdown and Python fixtures get one (add-entity-descriptions)"
for name in README.md context_tools.py; do
  DESC_ID="$(psql_value "
    SELECT entity_id FROM opencg.entity
    WHERE source_uri = '${SOURCE_PREFIX}${name}' AND parent_entity_id IS NULL
  ")"
  [ -n "$DESC_ID" ] || fail "no current-run parent entity for $name"
  [ "$name" = README.md ] && DESC_README_ID="$DESC_ID"
  acurl -fsS "$PIPELINE_URL/entities/$DESC_ID" | python3 -c '
import json, sys
desc = json.load(sys.stdin).get("description")
assert isinstance(desc, str) and desc.strip(), f"{sys.argv[1]}: description is {desc!r}"
assert len(desc) <= 300 and "\n" not in desc, f"{sys.argv[1]}: description breaks the 300-character, one-line rule: {desc!r}"
' "$name" || fail "GET /entities/$DESC_ID ($name) has no description"
done
pass "README.md and context_tools.py each have a description through GET /entities/{id}"

if oidc; then
  say "Entity descriptions: a reader gets a 404 for the confidential copy's detail"
  LEGAL_PARENT="$(psql_value "
    SELECT entity_id FROM opencg.entity
    WHERE source_uri = '${LEGAL_PREFIX}README.md' AND parent_entity_id IS NULL
  ")"
  [ -n "$LEGAL_PARENT" ] || fail "no confidential:legal parent entity for README.md"
  LEGAL_DETAIL_CODE="$(acurl_as opencg-smoke-reader -s -o /dev/null -w '%{http_code}' \
    "$PIPELINE_URL/entities/$LEGAL_PARENT")"
  [ "$LEGAL_DETAIL_CODE" = 404 ] \
    || fail "reader GET /entities/$LEGAL_PARENT (confidential:legal) returned $LEGAL_DETAIL_CODE, expected 404"
  # Control: the same reader can read the internal copy of the same file.
  INTERNAL_DETAIL_CODE="$(acurl_as opencg-smoke-reader -s -o /dev/null -w '%{http_code}' \
    "$PIPELINE_URL/entities/$DESC_README_ID")"
  [ "$INTERNAL_DETAIL_CODE" = 200 ] \
    || fail "reader GET /entities/$DESC_README_ID (internal) returned $INTERNAL_DETAIL_CODE, expected 200"
  pass "reader gets 404 for the confidential:legal entity's detail (200 for the internal copy), so its description isn't returned"
else
  skip_auth "reader gets 404 for the confidential:legal entity's detail"
fi

say "Tombstone a current-run chunk"
ENTITY_ID="$(psql_value "
  SELECT entity_id
  FROM opencg.entity
  WHERE source_uri LIKE '${SOURCE_PREFIX}%'
    AND parent_entity_id IS NOT NULL
    AND tombstoned_at IS NULL
  ORDER BY created_at
  LIMIT 1
")"
[ -n "$ENTITY_ID" ] || fail "no current-run chunk available for tombstone"
TS="$(acurl -fsS -X DELETE "$PIPELINE_URL/entities/$ENTITY_ID")"
printf '%s' "$TS" | python3 -c \
  'import json,sys; assert json.load(sys.stdin).get("tombstoned_at")'
pass "tombstoned current-run entity $ENTITY_ID"

if oidc; then
  say "Auth: a reader is refused a tombstone, and the denial is audited"
  READER_TARGET="$(psql_value "
    SELECT entity_id
    FROM opencg.entity
    WHERE source_uri LIKE '${SOURCE_PREFIX}%'
      AND parent_entity_id IS NOT NULL
      AND tombstoned_at IS NULL
      AND entity_id <> '$ENTITY_ID'
    ORDER BY created_at
    LIMIT 1
  ")"
  [ -n "$READER_TARGET" ] || fail "no second current-run chunk for the reader tombstone check"
  READER_BODY="$(mktemp)"
  READER_CODE="$(acurl_as opencg-smoke-reader -s -o "$READER_BODY" -w '%{http_code}' \
    -X DELETE "$PIPELINE_URL/entities/$READER_TARGET")"
  READER_ERR="$(python3 -c '
import json, sys
detail = json.load(open(sys.argv[1])).get("detail", {})
print(detail.get("code"), detail.get("reason"))
' "$READER_BODY" 2>/dev/null || true)"
  rm -f "$READER_BODY"
  [ "$READER_CODE" = 403 ] || fail "reader DELETE /entities/$READER_TARGET returned $READER_CODE (want 403)"
  [ "${READER_ERR%% *}" = forbidden ] || fail "reader tombstone 403 body code is '${READER_ERR%% *}' (want forbidden)"
  STILL_LIVE="$(psql_value "SELECT tombstoned_at IS NULL FROM opencg.entity WHERE entity_id = '$READER_TARGET'")"
  [ "$STILL_LIVE" = t ] || fail "reader's denied tombstone changed $READER_TARGET"
  DENY_ROW="$(psql_value "
    SELECT decision || ' ' || reason || ' ' || policy_package
    FROM opencg.access_audit_log
    WHERE principal = '$READER_PRINCIPAL'
      AND action = 'entity.tombstone'
      AND resource = '$READER_TARGET'
    ORDER BY id DESC
    LIMIT 1
  ")"
  case "$DENY_ROW" in
    "deny "*" opencg.admin") ;;
    *) fail "no access_audit_log deny row for $READER_PRINCIPAL on $READER_TARGET (got '$DENY_ROW')" ;;
  esac
  ALLOW_ROW="$(psql_value "
    SELECT count(*)
    FROM opencg.access_audit_log
    WHERE principal = '$SMOKE_PRINCIPAL'
      AND action = 'entity.tombstone'
      AND resource = '$ENTITY_ID'
      AND decision = 'allow'
  ")"
  [ "${ALLOW_ROW:-0}" -ge 1 ] || fail "no access_audit_log allow row for $SMOKE_PRINCIPAL's tombstone of $ENTITY_ID"
  pass "reader got 403 forbidden (${READER_ERR#* }); entity unchanged; access_audit_log: deny for $READER_PRINCIPAL, allow for $SMOKE_PRINCIPAL"

  say "Entitlement: admin without legal role gets 404 on confidential:legal tombstone, audited as deny"
  LEGAL_TARGET="${LEGAL_IDS%% *}"
  [ -n "$LEGAL_TARGET" ] || fail "no confidential:legal entity id available for tombstone entitlement check"
  LEGAL_TS_BODY="$(mktemp)"
  LEGAL_TS_CODE="$(acurl -s -o "$LEGAL_TS_BODY" -w '%{http_code}'     -X DELETE "$PIPELINE_URL/entities/$LEGAL_TARGET")"
  LEGAL_TS_OK="$(python3 -c '
import json, sys
print("ok" if json.load(open(sys.argv[1])) == {"detail": "entity not found"} else "bad")
' "$LEGAL_TS_BODY" 2>/dev/null || echo bad)"
  LEGAL_TS_RAW="$(cat "$LEGAL_TS_BODY")"
  rm -f "$LEGAL_TS_BODY"
  [ "$LEGAL_TS_CODE" = 404 ]     || fail "admin without legal role DELETE /entities/$LEGAL_TARGET returned $LEGAL_TS_CODE (want 404)"
  [ "$LEGAL_TS_OK" = ok ]     || fail "hidden entity tombstone 404 body is '$LEGAL_TS_RAW' (want {"detail":"entity not found"})"
  LEGAL_STILL_LIVE="$(psql_value "SELECT tombstoned_at IS NULL FROM opencg.entity WHERE entity_id = '$LEGAL_TARGET'")"
  [ "$LEGAL_STILL_LIVE" = t ] || fail "denied entitlement tombstone changed $LEGAL_TARGET"
  LEGAL_DENY_ROW="$(psql_value "
    SELECT decision || ' ' || reason || ' ' || policy_package
    FROM opencg.access_audit_log
    WHERE principal = '$SMOKE_PRINCIPAL'
      AND action = 'entity.tombstone'
      AND resource = '$LEGAL_TARGET'
      AND coalesce(policy_revision, '') <> ''
    ORDER BY id DESC
    LIMIT 1
  ")"
  case "$LEGAL_DENY_ROW" in
    "deny "*" opencg.entitlement") ;;
    *) fail "no access_audit_log entitlement deny row for $SMOKE_PRINCIPAL on $LEGAL_TARGET (got '$LEGAL_DENY_ROW')" ;;
  esac
  LEGAL_ALLOW_ROWS="$(psql_value "
    SELECT count(*)
    FROM opencg.access_audit_log
    WHERE principal = '$SMOKE_PRINCIPAL'
      AND action = 'entity.tombstone'
      AND resource = '$LEGAL_TARGET'
      AND decision = 'allow'
  ")"
  [ "${LEGAL_ALLOW_ROWS:-0}" -eq 0 ]     || fail "unexpected access_audit_log allow row for $SMOKE_PRINCIPAL on denied $LEGAL_TARGET"
  pass "admin without legal role got 404 on confidential:legal tombstone; entity unchanged; entitlement deny audited"
else
  skip_auth "reader tombstone 403 + entitlement tombstone 404 + access_audit_log deny rows"
fi

say "Verify the tombstoned chunk is no longer retrieved"
AFTER="$(acurl -fsS -X POST "$PIPELINE_URL/retrieve" \
  -H 'content-type: application/json' \
  -d "{
    \"correlation_id\": \"smoke-$RUN_ID-after-tombstone\",
    \"identity\": {\"principal\":\"local-dev\",\"roles\":[\"admin\",\"reader\"],\"tenant\":\"default\"},
    \"tool\": \"retrieve_for_context\",
    \"query\": \"amber-context protocol $RUN_TOKEN\",
    \"top_k\": 10,
    \"token_budget\": 2000
  }")"
printf '%s' "$AFTER" | python3 -c '
import json, sys
entity_id = sys.argv[1]
returned = [item["entity_id"] for item in json.load(sys.stdin)["fragments"]]
assert entity_id not in returned, f"tombstoned {entity_id} still retrieved: {returned}"
' "$ENTITY_ID"
pass "tombstoned entity excluded from /retrieve"

say "Verify ingestion connector proxy"
acurl -fsS "$PIPELINE_URL/ingestion/connectors" | python3 -c '
import json, sys
assert any(item["name"] == "git" and item["supported"] for item in json.load(sys.stdin))
'
pass "git connector advertised"

say "Background enrichment: the worker is healthy and the fixture's README has one ingest event"
ENRICHMENT_URL="${ENRICHMENT_URL:-http://localhost:$(cfg OPENCG__ENRICHMENT__HOST_PORT 8190)}"
curl -fsS "$ENRICHMENT_URL/healthz" | python3 -c 'import json, sys; assert json.load(sys.stdin)["status"] == "ok"' \
  || fail "enrichment worker /healthz at $ENRICHMENT_URL is not ok"
# enrichment_events ENTITY_ID: ENTITY_ID's entries on the ingest-event stream
# since the smoke started (less a minute for clock skew), as a JSON list.
enrichment_events() {
  "${COMPOSE[@]}" exec -T ingestion uv run --package opencg-ingestion python -c '
import json, os, sys
import redis
from opencg_ingestion.enrichment.events import INGEST_STREAM
client = redis.from_url(os.environ["OPENCG__VALKEY__URL"], decode_responses=True)
entries = client.xrange(INGEST_STREAM, min=sys.argv[1])
print(json.dumps([{"id": i, "fields": f} for i, f in entries if f.get("entity_id") == sys.argv[2]]))
' "$((${SMOKE_START_NS%000000000} - 60))000" "$1" </dev/null
}
README_ROW="$(psql_value "
  SELECT entity_id, content_hash FROM opencg.entity
  WHERE source_uri = '${SOURCE_PREFIX}README.md' AND parent_entity_id IS NULL
")"
IFS='|' read -r README_ID README_HASH <<<"$README_ROW"
[ -n "$README_ID" ] || fail "no current-run parent entity for README.md"
README_EVENTS="$(enrichment_events "$README_ID")" || fail "could not read the enrichment stream"
README_EVENT_ID="$(printf '%s' "$README_EVENTS" | python3 -c '
import json, sys
events = json.load(sys.stdin)
assert len(events) == 1, f"want one event for the README, got {events}"
fields = events[0]["fields"]
want = {"type": "document_created", "content_hash": sys.argv[1], "source_uri": sys.argv[2]}
assert {k: fields.get(k) for k in want} == want, fields
print(events[0]["id"])
' "$README_HASH" "${SOURCE_PREFIX}README.md")" || fail "the README's ingest event is missing or wrong"
pass "worker /healthz ok; one document_created event ($README_EVENT_ID) for README.md at its content hash"

say "Background enrichment: a forced freshness sweep marks the back-dated README stale"
README_FRESHNESS_ROW="$(psql_value "
  SELECT last_verified_at, freshness_state FROM opencg.entity WHERE entity_id = '$README_ID'
")"
IFS='|' read -r README_VERIFIED README_FRESHNESS <<<"$README_FRESHNESS_ROW"
[ "$README_FRESHNESS" = fresh ] || fail "README freshness_state is '$README_FRESHNESS' before the sweep (want fresh)"
psql_value "
  UPDATE opencg.entity SET last_verified_at = now() - interval '400 days' WHERE entity_id = '$README_ID'
" >/dev/null || fail "could not back-date last_verified_at on $README_ID"
# Another worker holding the sweep's lock makes the run report a skip; retry.
force_freshness_sweep() {
  local out
  out="$("${COMPOSE[@]}" exec -T enrichment-worker \
    uv run --package opencg-ingestion opencg-ingest enrichment run freshness_sweep </dev/null)" || return
  grep -qx 'freshness_sweep: ran' <<<"$out"
}
SWEPT_STATE=""
if wait_until 30 force_freshness_sweep; then
  SWEPT_STATE="$(psql_value "SELECT freshness_state FROM opencg.entity WHERE entity_id = '$README_ID'")"
fi
psql_value "
  UPDATE opencg.entity SET last_verified_at = '$README_VERIFIED', freshness_state = '$README_FRESHNESS'
  WHERE entity_id = '$README_ID'
" >/dev/null || fail "could not restore last_verified_at and freshness_state on $README_ID"
[ -n "$SWEPT_STATE" ] || fail "opencg-ingest enrichment run freshness_sweep did not run within 30s"
[ "$SWEPT_STATE" = stale ] || fail "README freshness_state is '$SWEPT_STATE' after the sweep (want stale)"
pass "the forced sweep moved README.md from fresh to stale; last_verified_at and freshness_state restored"

ingest_enrichment_fixture() {
  local filler="" revision
  for _ in $(seq 1 18); do
    filler+="The openCG catalogue keeps context windows small for an AI tool. "
  done
  fixture_new "$ENRICH_RUN_ID"
  fixture_put "$ENRICH_RUN_ID" enrichment.md "# Smoke enrichment

Smoke run: $ENRICH_RUN_ID. $filler

## Second section

Smoke run: $ENRICH_RUN_ID. $filler"
  fixture_commit "$ENRICH_RUN_ID"
  revision="$("${COMPOSE[@]}" exec -T ingestion git -C "$(fixture_dir "$ENRICH_RUN_ID")" rev-parse HEAD)" \
    || return
  fixture_register "$ENRICH_RUN_ID" "$revision"
  fixture_ingest "$ENRICH_RUN_ID" stub internal
}
run_timed "Background enrichment: ingest a two-chunk fixture document" \
  "$SMOKE_INGEST_TIMEOUT_SECONDS" ingest_enrichment_fixture

say "Background enrichment: relationship inference on its ingest event writes a cross-chunk candidate edge"
ENRICH_PREFIX="$(fixture_prefix "$ENRICH_RUN_ID")"
ENRICH_ROW="$(psql_value "
  SELECT p.entity_id, count(c.entity_id)
  FROM opencg.entity p
  LEFT JOIN opencg.entity c ON c.parent_entity_id = p.entity_id AND c.tombstoned_at IS NULL
  WHERE p.source_uri = '${ENRICH_PREFIX}enrichment.md' AND p.parent_entity_id IS NULL
  GROUP BY p.entity_id
")"
IFS='|' read -r ENRICH_ID ENRICH_CHUNKS <<<"$ENRICH_ROW"
[ -n "$ENRICH_ID" ] || fail "no parent entity for ${ENRICH_PREFIX}enrichment.md"
[ "$ENRICH_CHUNKS" = 2 ] || fail "the enrichment fixture document has $ENRICH_CHUNKS chunks (want 2)"
ENRICH_EVENT="$(enrichment_events "$ENRICH_ID" | python3 -c '
import json, sys
events = json.load(sys.stdin)
assert len(events) == 1, f"want one event, got {events}"
print(json.dumps(events[0]["fields"]))
')" || fail "the enrichment fixture document does not have exactly one ingest event"
# The stack's worker runs with inference off (it spends tokens), so the job runs
# here, on the stream entry, with the chat stub. A worker with inference on
# handles the entry itself with its own model, so there is nothing to assert.
INFER_OUT="$("${COMPOSE[@]}" exec -T \
  -e OPENCG__PROVIDERS__CHAT__ADAPTER=ollama \
  -e OPENCG__PROVIDERS__CHAT__BASE_URL=http://smoke-chat:11434 \
  -e OPENCG__PROVIDERS__CHAT__PROVIDER=ollama \
  -e OPENCG__PROVIDERS__CHAT__MODEL=smoke-chat \
  -e OPENCG__PROVIDERS__CHAT__API_KEY= \
  enrichment-worker uv run --package opencg-ingestion python -c '
import asyncio, json, sys
from opencg_ingestion.enrichment import inference
from opencg_pipeline.registry import build_chat
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import load_config

async def main():
    cfg = load_config()
    if cfg.enrichment.inference.enabled:
        print("worker")
        return
    catalog = CatalogStore(cfg.postgres.url)
    await catalog.connect()
    chat = build_chat(cfg.endpoint_for("chat"))
    try:
        print(await inference.make_event_handler(catalog, chat, cfg)(json.loads(sys.argv[1])))
    finally:
        await chat.close()
        await catalog.close()

asyncio.run(main())
' "$ENRICH_EVENT" </dev/null)" || fail "the relationship-inference job failed on $ENRICH_ID"
if [ "$INFER_OUT" = worker ]; then
  printf '\e[33m○ skipped: the enrichment worker runs inference with its own chat model; no stub edge to check\e[0m\n'
else
  [ "$INFER_OUT" = ok ] || fail "the relationship-inference job returned '$INFER_OUT' for $ENRICH_ID (want ok)"
  INFERRED="$(psql_value "
    SELECT e.edge_id || ' ' || e.type || ' ' || e.state || ' ' || count(DISTINCT v.entity_id)
    FROM opencg.relationship_edge e
    JOIN opencg.relationship_evidence v ON v.edge_id = e.edge_id
    JOIN opencg.entity chunk ON chunk.entity_id = v.entity_id
    WHERE chunk.parent_entity_id = '$ENRICH_ID'
      AND e.extractor_version LIKE 'relationship-inference/v1/%'
      AND v.extractor_version LIKE 'relationship-inference/v1/%'
    GROUP BY e.edge_id
  ")"
  read -r INFERRED_EDGE INFERRED_TYPE INFERRED_STATE INFERRED_CHUNKS <<<"$INFERRED"
  [ -n "$INFERRED_EDGE" ] && [ "$(wc -l <<<"$INFERRED")" -eq 1 ] \
    || fail "want one relationship-inference/v1/ edge on $ENRICH_ID's chunks, got: ${INFERRED:-none}"
  [ "$INFERRED_TYPE $INFERRED_STATE $INFERRED_CHUNKS" = "depends_on candidate 2" ] \
    || fail "inferred edge $INFERRED_EDGE is '$INFERRED_TYPE $INFERRED_STATE' with evidence from $INFERRED_CHUNKS chunks (want 'depends_on candidate' from 2)"
  INFERRED_AUDIT="$(psql_value "
    SELECT actor FROM opencg.graph_audit_log
    WHERE target_kind = 'edge' AND target_id = '$INFERRED_EDGE' AND to_state = 'candidate'
  ")"
  [ "$INFERRED_AUDIT" = enrichment-worker ] \
    || fail "graph_audit_log for inferred edge $INFERRED_EDGE has actor '${INFERRED_AUDIT:-none}' (want enrichment-worker)"
  JOB_STATUS="$(psql_value "
    SELECT status FROM opencg.enrichment_job_state
    WHERE entity_id = '$ENRICH_ID' AND job = 'relationship_inference'
  ")"
  # The prune removes the copy's entities, concepts and edges; this row is ours alone.
  psql_value "
    DELETE FROM opencg.enrichment_job_state WHERE entity_id = '$ENRICH_ID'
  " >/dev/null || fail "could not remove the job-state row for $ENRICH_ID"
  [ "$JOB_STATUS" = ok ] || fail "enrichment_job_state for $ENRICH_ID is '${JOB_STATUS:-none}' (want ok)"
  pass "candidate depends_on edge $INFERRED_EDGE (relationship-inference/v1/smoke-chat) joins concepts from 2 chunks; audited as enrichment-worker; job state ok"
fi

say "Verify current-run Graphifyy graph"
CODE_COUNTS="$(psql_value "
  SELECT
    count(DISTINCT c.concept_id),
    count(DISTINCT e.edge_id),
    count(DISTINCT chunk.entity_id)
  FROM opencg.entity parent
  LEFT JOIN opencg.concept c ON c.source_entity_id = parent.entity_id
  LEFT JOIN opencg.relationship_evidence ev ON ev.entity_id = parent.entity_id
  LEFT JOIN opencg.relationship_edge e
    ON e.edge_id = ev.edge_id AND e.extractor_version LIKE 'graphifyy/%'
  LEFT JOIN opencg.entity chunk
    ON chunk.parent_entity_id = parent.entity_id AND chunk.metadata ? 'symbol_id'
  WHERE parent.source_uri LIKE '${SOURCE_PREFIX}%'
")"
IFS='|' read -r CONCEPT_COUNT CODE_EDGE_COUNT SYMBOL_COUNT <<<"$CODE_COUNTS"
if [ "${CONCEPT_COUNT:-0}" -lt 2 ] || [ "${CODE_EDGE_COUNT:-0}" -lt 1 ] || [ "${SYMBOL_COUNT:-0}" -lt 1 ]; then
  fail "current-run code graph incomplete: concepts=$CONCEPT_COUNT edges=$CODE_EDGE_COUNT symbols=$SYMBOL_COUNT"
fi
pass "code graph populated: concepts=$CONCEPT_COUNT edges=$CODE_EDGE_COUNT symbols=$SYMBOL_COUNT"

say "Verify relationship vocabulary"
VOCAB="$(acurl -fsS "$PIPELINE_URL/graph/vocab")"
EXPECTED_VOCAB="depends_on defined_in supersedes mentions related_to causes derived_from"
MISSING_VOCAB="$(printf '%s' "$VOCAB" | python3 -c '
import json, sys
expected = set(sys.argv[1].split())
actual = {item["name"] for item in json.load(sys.stdin)["items"]}
print(" ".join(sorted(expected - actual)))
' "$EXPECTED_VOCAB")"
[ -z "$MISSING_VOCAB" ] || fail "missing relationship names: $MISSING_VOCAB"
pass "seven seeded relationship names present"

say "Resolve current-run candidate relationship"
EDGE_ROW="$(psql_value "
  SELECT e.edge_id, e.from_concept_id
  FROM opencg.relationship_edge e
  JOIN opencg.relationship_evidence ev ON ev.edge_id = e.edge_id
  JOIN opencg.entity entity ON entity.entity_id = ev.entity_id
  WHERE entity.source_uri LIKE '${SOURCE_PREFIX}%'
    AND e.state = 'candidate'
    AND e.extractor_version LIKE 'text-extractor/%'
  ORDER BY e.confidence DESC, e.created_at DESC
  LIMIT 1
")"
IFS='|' read -r EDGE_ID CONCEPT_ID <<<"$EDGE_ROW"
[ -n "$EDGE_ID" ] && [ -n "$CONCEPT_ID" ] || fail "no current-run candidate edge found"
CANDIDATES="$(acurl -fsS "$PIPELINE_URL/graph/edges?state=candidate&limit=200")"
printf '%s' "$CANDIDATES" | python3 -c '
import json, sys
edge_id = sys.argv[1]
assert any(item["edge_id"] == edge_id for item in json.load(sys.stdin)["items"])
' "$EDGE_ID"
pass "candidate review queue contains current-run edge $EDGE_ID"

say "Traverse current-run concept"
TRAVERSE="$(acurl -fsS "$PIPELINE_URL/graph/traverse?concept_id=$CONCEPT_ID&depth=2&include_candidates=true")"
TRAVERSE_EDGES="$(printf '%s' "$TRAVERSE" | python3 -c \
  'import json,sys; print(len(json.load(sys.stdin)["edges"]))')"
[ "$TRAVERSE_EDGES" -ge 1 ] || fail "graph traversal returned no edges"
pass "graph traversal returned $TRAVERSE_EDGES edge(s)"

say "Promote current-run candidate and verify graph audit"
PROMOTED="$(acurl -fsS -X POST "$PIPELINE_URL/graph/edges/$EDGE_ID/promote" \
  -H 'content-type: application/json' \
  -d '{"reason":"deterministic full-smoke verification"}')"
printf '%s' "$PROMOTED" | python3 -c \
  'import json,sys; assert json.load(sys.stdin)["state"] == "confirmed"'
GRAPH_AUDIT_COUNT="$(psql_value "
  SELECT count(*)
  FROM opencg.graph_audit_log
  WHERE target_kind = 'edge'
    AND target_id = '$EDGE_ID'
    AND to_state = 'confirmed'
")"
[ "${GRAPH_AUDIT_COUNT:-0}" -ge 1 ] || fail "no graph audit row found for $EDGE_ID"
pass "candidate promoted and append-only graph audit row written"
if oidc; then
  GRAPH_ACTOR="$(psql_value "
    SELECT actor
    FROM opencg.graph_audit_log
    WHERE target_kind = 'edge' AND target_id = '$EDGE_ID' AND to_state = 'confirmed'
    ORDER BY created_at DESC
    LIMIT 1
  ")"
  [ "$GRAPH_ACTOR" = "$SMOKE_PRINCIPAL" ] \
    || fail "graph_audit_log actor for $EDGE_ID is '$GRAPH_ACTOR' (want $SMOKE_PRINCIPAL)"
  pass "graph_audit_log actor is the service account $SMOKE_PRINCIPAL"
else
  skip_auth "graph_audit_log actor is the service account"
fi

say "Ontology: the run's concepts are kinded and their lineage reaches a document"
KIND_ID="$(psql_value "
  SELECT c.kind_id FROM opencg.concept c
  JOIN opencg.concept_kind k ON k.kind_id = c.kind_id AND k.state <> 'tombstoned'
  WHERE c.name = 'Smoke catalogue $RUN_ID'
")"
[ -n "$KIND_ID" ] || fail "extraction gave 'Smoke catalogue $RUN_ID' no kind"
acurl -fsS "$PIPELINE_URL/graph/concepts?kind_id=$KIND_ID&limit=200" | python3 -c '
import json, sys
names = {c["name"] for c in json.load(sys.stdin)["items"]}
run = sys.argv[1]
missing = {f"Smoke catalogue {run}", f"Context windows {run}"} - names
assert not missing, f"concepts not kinded: {missing}"
' "$RUN_ID" || fail "the run's concepts are not listed under kind $KIND_ID"
acurl -fsS "$PIPELINE_URL/graph/lineage/concept/$CONCEPT_ID" | python3 -c '
import json, sys
body = json.load(sys.stdin)
prefix = sys.argv[1]
inputs = [i for row in body["items"] for i in row["inputs"] if i.get("entity_id")]
hits = [
    i for i in inputs
    if (i.get("source_uri") or "").startswith(prefix) and i.get("source_revision") and i.get("parent_entity_id")
]
assert hits, f"no lineage input from {prefix} with a revision and a parent document: {body}"
assert {"items", "total"} <= set(body) and "withheld" not in json.dumps(body), body
' "$SOURCE_PREFIX" || fail "lineage of $CONCEPT_ID does not reach a $SOURCE_PREFIX document"
pass "kind $KIND_ID lists the run's concepts; lineage of $CONCEPT_ID cites a chunk with its source URI, revision and document"

say "Ossie import: a semantic model becomes kinded concepts, and re-importing it writes nothing"
OSSIE_MODEL="smoke_${RUN_ID//-/_}"
ossie_body() {
  python3 -c '
import json, sys
model, classification = sys.argv[1], sys.argv[2]
doc = f"""version: 0.3.0.dev0
name: {model}
datasets:
  - name: {model}_orders
    source: smoke.public.orders
    description: Orders placed in smoke run {model}
    fields:
      - {{name: amount, expression: {{sql: amount}}}}
      - {{name: customer_id, expression: {{sql: customer_id}}}}
  - name: {model}_customers
    source: smoke.public.customers
    fields:
      - {{name: id, expression: {{sql: id}}}}
relationships:
  - name: {model}_orders_to_customers
    from: {model}_orders
    to: {model}_customers
    from_columns: [customer_id]
    to_columns: [id]
"""
print(json.dumps({"document": doc, "classification": classification}))
' "$OSSIE_MODEL" "$1"
}
ossie_import() {
  acurl_as "$1" -s -o "$OSSIE_OUT" -w '%{http_code}' -X POST "$PIPELINE_URL/graph/import/ossie" \
    -H 'content-type: application/json' -H "x-correlation-id: ${3:-smoke-$RUN_ID-ossie}" \
    -d "$(ossie_body "$2")"
}
OSSIE_OUT="$(mktemp)"
[ "$(ossie_import opencg-smoke internal)" = 200 ] || fail "Ossie import failed: $(cat "$OSSIE_OUT")"
python3 -c '
import json, sys
body = json.load(open(sys.argv[1]))
assert body["status"] == "imported" and body["datasets"] == 2 and body["fields"] == 3, body
assert body["relationships"] == 1, body
' "$OSSIE_OUT" || fail "unexpected Ossie import result: $(cat "$OSSIE_OUT")"
# The model's own rows: its entity, the lineage rows citing it, the graph audit
# rows naming it, and its source, evidence and link-evidence rows.
ossie_rows() {
  psql_value "
    WITH m AS (SELECT entity_id FROM opencg.entity
               WHERE source = 'ossie' AND source_uri = 'ossie://$OSSIE_MODEL')
    SELECT concat_ws(':',
      (SELECT md5(e.updated_at::text || e.content_hash || e.classification || e.source_revision)
         FROM opencg.entity e JOIN m USING (entity_id)),
      (SELECT count(*) FROM opencg.graph_provenance_input i JOIN m USING (entity_id)),
      (SELECT count(*) FROM opencg.graph_audit_log a, m
         WHERE a.after->>'entity_id' = m.entity_id::text),
      (SELECT md5(coalesce(string_agg(s.concept_id::text || s.last_seen_at::text, ',' ORDER BY s.concept_id), ''))
         FROM opencg.concept_source s JOIN m USING (entity_id)),
      (SELECT md5(coalesce(string_agg(r.evidence_id::text, ',' ORDER BY r.evidence_id), ''))
         FROM opencg.relationship_evidence r JOIN m USING (entity_id)),
      (SELECT md5(coalesce(string_agg(l.evidence_id::text || l.created_at::text, ',' ORDER BY l.evidence_id), ''))
         FROM opencg.concept_link_evidence l JOIN m USING (entity_id)))"
}
OSSIE_BEFORE="$(ossie_rows)"
[ "$(ossie_import opencg-smoke internal "smoke-$RUN_ID-ossie-again")" = 200 ] \
  || fail "Ossie re-import failed: $(cat "$OSSIE_OUT")"
python3 -c 'import json, sys; assert json.load(open(sys.argv[1]))["status"] == "unchanged"' "$OSSIE_OUT" \
  || fail "re-importing the same model was not unchanged: $(cat "$OSSIE_OUT")"
# The model's rows are untouched, and the request left exactly one allow row.
[ "$(ossie_rows)" = "$OSSIE_BEFORE" ] \
  || fail "the unchanged re-import wrote rows: $OSSIE_BEFORE -> $(ossie_rows)"
[ "$(psql_value "SELECT count(*) FROM opencg.access_audit_log
    WHERE correlation_id = 'smoke-$RUN_ID-ossie-again' AND decision = 'allow'")" = 1 ] \
  || fail "the unchanged re-import did not write exactly one access-audit allow row"
OSSIE_CONCEPT="$(psql_value "SELECT concept_id FROM opencg.concept WHERE name = '${OSSIE_MODEL}_orders'")"
[ -n "$OSSIE_CONCEPT" ] || fail "the import wrote no concept ${OSSIE_MODEL}_orders"
# The relationship is a `references` edge from the many side, with the model as evidence,
# reflected into AGE under the new label.
[ "$(psql_value "
    SELECT count(*) FROM opencg.relationship_edge r
    JOIN opencg.concept f ON f.concept_id = r.from_concept_id
    JOIN opencg.concept t ON t.concept_id = r.to_concept_id
    JOIN opencg.relationship_evidence ev ON ev.edge_id = r.edge_id
    JOIN opencg.entity e ON e.entity_id = ev.entity_id
    WHERE r.type = 'references' AND r.state = 'confirmed'
      AND f.name = '${OSSIE_MODEL}_orders' AND t.name = '${OSSIE_MODEL}_customers'
      AND e.source_uri = 'ossie://$OSSIE_MODEL'
      AND ev.span = 'relationships/${OSSIE_MODEL}_orders_to_customers'")" = 1 ] \
  || fail "the relationship did not become one references edge with the model as evidence"
[ "$(psql_value "
    LOAD 'age'; SET search_path = ag_catalog, \"\$user\", public;
    SELECT count(*) FROM cypher('opencg', \$\$
      MATCH (:Concept {name: '${OSSIE_MODEL}_orders'})-[r:references]->(:Concept)
      RETURN r \$\$) AS (r agtype)" | tail -1)" = 1 ] \
  || fail "the references edge is not in the AGE graph"
OSSIE_KIND="$(acurl_as opencg-smoke-reader -fsS "$PIPELINE_URL/graph/concepts/$OSSIE_CONCEPT" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin).get("kind_id") or "")')"
[ -n "$OSSIE_KIND" ] && [ "$(psql_value "SELECT dedupe_key FROM opencg.concept_kind
    WHERE kind_id = '$OSSIE_KIND' AND origin = 'ossie'")" = "semantic dataset" ] \
  || fail "the imported dataset ${OSSIE_MODEL}_orders has no Semantic dataset kind"
acurl_as opencg-smoke-reader -fsS "$PIPELINE_URL/graph/lineage/concept/$OSSIE_CONCEPT" | python3 -c '
import json, sys
rows = [r for r in json.load(sys.stdin)["items"] if r["activity"] == "import"]
assert rows and any(i.get("source") == "ossie" and i.get("source_revision") for r in rows for i in r["inputs"]), rows
' || fail "the imported concept's lineage does not reach the Ossie model"
if oidc; then
  [ "$(ossie_import opencg-smoke confidential:legal)" = 403 ] \
    || fail "an admin without legal imported a confidential:legal model: $(cat "$OSSIE_OUT")"
  [ "$(ossie_import opencg-smoke-reader public)" = 403 ] || fail "a reader imported a model"
fi
rm -f "$OSSIE_OUT"
OSSIE_OUT=""
pass "model $OSSIE_MODEL imported, unchanged on re-import, lineage reaches the model; refusals hold"

if oidc; then
  say "Graph entitlement: opencg-smoke does not see the confidential:legal run's graph"
  LEGAL_CONCEPTS="$(psql_value "
    SELECT string_agg(concept_id::text, ' ' ORDER BY name)
    FROM opencg.concept
    WHERE name IN ('Smoke catalogue $LEGAL_RUN_ID', 'Context windows $LEGAL_RUN_ID')
  ")"
  read -r LEGAL_CONCEPT _ <<<"$LEGAL_CONCEPTS"
  [ -n "$LEGAL_CONCEPT" ] || fail "the confidential:legal copy produced no text concepts for $LEGAL_RUN_ID"
  # An edge evidenced only by the legal copy: hidden from opencg-smoke.
  LEGAL_EDGE="$(psql_value "
    SELECT e.edge_id
    FROM opencg.relationship_edge e
    WHERE e.from_concept_id::text = ANY(string_to_array('$LEGAL_CONCEPTS', ' '))
      AND NOT EXISTS (
        SELECT 1 FROM opencg.relationship_evidence ev
        WHERE ev.edge_id = e.edge_id
          AND NOT (ev.entity_id::text = ANY(string_to_array('$LEGAL_IDS', ' ')))
      )
    LIMIT 1
  ")"
  [ -n "$LEGAL_EDGE" ] || fail "no edge evidenced only by the confidential:legal copy"

  graph_status() { acurl_as "$1" -s -o /dev/null -w '%{http_code}' "${@:3}" "$PIPELINE_URL$2"; }
  # Same body shape as for a run ID nobody ingested.
  acurl_as opencg-smoke -fsS "$PIPELINE_URL/graph/concepts?search=$LEGAL_RUN_ID&limit=200" | python3 -c '
import json, sys
body = json.load(sys.stdin)
assert body["items"] == [] and body["total"] == 0 and body["has_more"] is False, body
' || fail "opencg-smoke's concept search for $LEGAL_RUN_ID returned concepts"
  [ "$(graph_status opencg-smoke "/graph/concepts/$LEGAL_CONCEPT")" = 404 ] \
    || fail "opencg-smoke got the legal concept $LEGAL_CONCEPT by ID (want 404)"
  [ "$(graph_status opencg-smoke "/graph/traverse?concept_id=$LEGAL_CONCEPT&depth=2&include_candidates=true")" = 404 ] \
    || fail "opencg-smoke traversed from the legal concept $LEGAL_CONCEPT (want 404)"
  for state in candidate confirmed; do
    acurl_as opencg-smoke -fsS "$PIPELINE_URL/graph/edges?state=$state&limit=200" | python3 -c '
import json, sys
legal = set(sys.argv[1].split())
cited = [e["edge_id"] for e in json.load(sys.stdin)["items"] if legal & set(e.get("evidence_entity_ids") or [])]
assert not cited, f"edges citing confidential:legal entities: {cited}"
' "$LEGAL_IDS" || fail "opencg-smoke saw $state edges citing the confidential:legal copy"
  done

  PROMOTE_CODE="$(acurl_as opencg-smoke -s -o /dev/null -w '%{http_code}' \
    -X POST "$PIPELINE_URL/graph/edges/$LEGAL_EDGE/promote" -H 'content-type: application/json' -d '{}')"
  [ "$PROMOTE_CODE" = 404 ] || fail "opencg-smoke promoting the legal-only edge $LEGAL_EDGE returned $PROMOTE_CODE (want 404)"
  LEGAL_EDGE_STATE="$(psql_value "SELECT state FROM opencg.relationship_edge WHERE edge_id = '$LEGAL_EDGE'")"
  [ "$LEGAL_EDGE_STATE" = candidate ] || fail "the refused promote changed $LEGAL_EDGE to $LEGAL_EDGE_STATE"
  ITEM_DENY="$(psql_value "
    SELECT count(*)
    FROM opencg.access_audit_log
    WHERE principal = '$SMOKE_PRINCIPAL'
      AND action = 'graph.write'
      AND resource = '$LEGAL_EDGE'
      AND decision = 'deny'
      AND reason = 'item_not_entitled'
      AND policy_package = 'opencg.entitlement'
      AND coalesce(policy_revision, '') <> ''
  ")"
  [ "${ITEM_DENY:-0}" -ge 1 ] || fail "no item_not_entitled deny row for $SMOKE_PRINCIPAL on $LEGAL_EDGE"
  pass "legal run hidden from opencg-smoke: search empty, detail and traversal 404, no edge cites it; promote 404 with an item_not_entitled deny row"

  say "Graph entitlement: opencg-smoke-legal sees the confidential:legal run's graph"
  acurl_as opencg-smoke-legal -fsS "$PIPELINE_URL/graph/concepts?search=$LEGAL_RUN_ID&limit=200" | python3 -c '
import json, sys
names = {c["name"] for c in json.load(sys.stdin)["items"]}
run = sys.argv[1]
missing = {f"Smoke catalogue {run}", f"Context windows {run}"} - names
assert not missing, f"missing legal concepts: {missing}"
' "$LEGAL_RUN_ID" || fail "opencg-smoke-legal's concept search did not list the legal run's concepts"
  acurl_as opencg-smoke-legal -fsS "$PIPELINE_URL/graph/concepts/$LEGAL_CONCEPT" | python3 -c '
import json, sys
body = json.load(sys.stdin)
assert body["concept_id"] == sys.argv[1], body
assert body["neighbours_confirmed"] or body["neighbours_candidate"], body
' "$LEGAL_CONCEPT" || fail "opencg-smoke-legal could not open $LEGAL_CONCEPT with its edges"
  pass "legal run's concepts and edges returned to opencg-smoke-legal"

  say "Ontology entitlement: a kind grown only from confidential:legal chunks stays hidden"
  LEGAL_KIND="$(psql_value "
    SELECT kind_id FROM opencg.concept WHERE name = 'Smoke catalogue $LEGAL_RUN_ID'
  ")"
  [ -n "$LEGAL_KIND" ] || fail "the confidential:legal copy's concept has no kind"
  LEGAL_ONLY="$(psql_value "
    SELECT count(*) FROM opencg.kind_label l
    JOIN opencg.graph_provenance_input i ON i.provenance_id = l.provenance_id
    WHERE l.kind_id = '$LEGAL_KIND' AND l.field = 'name'
      AND i.entity_id IS NOT NULL AND i.classification <> 'confidential:legal'
  ")"
  [ "$LEGAL_ONLY" = 0 ] || fail "the legal copy's kind $LEGAL_KIND has a name from non-legal content"
  # No smoke account holds both admin and legal, so the review step is a direct
  # state change here; route tests cover the promote route for such a reviewer.
  set_legal_kind_state() {
    psql_value "
      UPDATE opencg.concept_kind SET state = '$1' WHERE kind_id = '$LEGAL_KIND';
      UPDATE opencg.kind_label SET state = '$2'
      WHERE kind_id = '$LEGAL_KIND' AND field IN ('name', 'definition') AND state <> 'rejected';
    " >/dev/null || fail "could not set the legal kind to $1"
  }
  set_legal_kind_state candidate candidate
  legal_kind_hidden() {
    [ "$(graph_status opencg-smoke "/graph/kinds/$LEGAL_KIND")" = 404 ] \
      || fail "opencg-smoke got the legal kind $LEGAL_KIND by ID ($1)"
    acurl_as opencg-smoke -fsS "$PIPELINE_URL/graph/kinds?limit=500" | python3 -c '
import json, sys
ids = [k["kind_id"] for k in json.load(sys.stdin)["items"]]
assert sys.argv[1] not in ids, ids
' "$LEGAL_KIND" || fail "opencg-smoke's kind list includes the legal kind ($1)"
    [ "$(graph_status opencg-smoke "/graph/lineage/kind/$LEGAL_KIND")" = 404 ] \
      || fail "opencg-smoke read the legal kind's lineage ($1)"
  }
  legal_kind_hidden "candidate"
  [ "$(graph_status opencg-smoke-legal "/graph/kinds/$LEGAL_KIND")" = 200 ] \
    || fail "opencg-smoke-legal could not open the legal kind $LEGAL_KIND"
  [ "$(graph_status opencg-smoke-legal "/graph/kinds/$LEGAL_KIND/promote" -X POST)" = 403 ] \
    || fail "opencg-smoke-legal (no admin role) was not refused graph.write on the legal kind"
  set_legal_kind_state confirmed confirmed
  legal_kind_hidden "confirmed"
  pass "legal kind $LEGAL_KIND hidden from opencg-smoke as a candidate and once confirmed; opencg-smoke-legal sees it"
else
  skip_auth "graph entitlement: legal run hidden from opencg-smoke and returned to opencg-smoke-legal"
fi

say "Call retrieve_for_context through the MCP server (HTTP transport)"
MCP_CORRELATION_ID="$(mcp_retrieve "$MCP_URL/mcp" "amber-context protocol $RUN_TOKEN")" \
  || fail "MCP retrieve_for_context call failed"
[ -n "$MCP_CORRELATION_ID" ] || fail "MCP result had no correlation_id"
pass "MCP retrieve_for_context returned correlation_id $MCP_CORRELATION_ID"
if oidc; then
  MCP_AUDIT="$(psql_value "
    SELECT principal || ' ' || coalesce(auth_method, '')
    FROM opencg.audit_log
    WHERE correlation_id = '$MCP_CORRELATION_ID'
    ORDER BY id DESC
    LIMIT 1
  ")"
  [ "$MCP_AUDIT" = "$SMOKE_PRINCIPAL oidc" ] \
    || fail "MCP call's audit_log row is '$MCP_AUDIT' (want '$SMOKE_PRINCIPAL oidc')"
  pass "MCP tools/call audited as $SMOKE_PRINCIPAL (auth_method oidc)"
else
  skip_auth "MCP tools/call audited under the service account"
fi

say "Access audit log is append-only and its init script re-applies (task 3.3)"
AUDIT_ROW_ID="$(psql_value "
  SELECT max(id) FROM opencg.access_audit_log
  WHERE action = 'entity.tombstone' AND resource = '$ENTITY_ID' AND decision = 'allow'
")"
[ -n "$AUDIT_ROW_ID" ] || fail "no access_audit_log allow row for the tombstone of $ENTITY_ID"
ROWS_BEFORE="$(psql_value "SELECT count(*) FROM opencg.access_audit_log")"
for statement in \
  "UPDATE opencg.access_audit_log SET reason = 'tampered' WHERE id = $AUDIT_ROW_ID" \
  "DELETE FROM opencg.access_audit_log WHERE id = $AUDIT_ROW_ID" \
  "TRUNCATE opencg.access_audit_log"; do
  # In a transaction that is rolled back anyway, so a missing trigger loses nothing.
  if OUT="$(psql_value "BEGIN; $statement; ROLLBACK;" 2>&1)"; then
    fail "access_audit_log accepted: $statement"
  fi
  grep -q 'forbidden' <<<"$OUT" || fail "unexpected error for '$statement': $OUT"
done
"${COMPOSE[@]}" exec -T postgres \
  sh -c 'psql -v ON_ERROR_STOP=1 --no-psqlrc -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  <"$ROOT/infra/postgres/init/070_access_audit.sql" >/dev/null \
  || fail "re-applying 070_access_audit.sql failed"
ROWS_AFTER="$(psql_value "SELECT count(*) FROM opencg.access_audit_log")"
[ "$ROWS_AFTER" -ge "$ROWS_BEFORE" ] || fail "access_audit_log lost rows ($ROWS_BEFORE -> $ROWS_AFTER)"
UNCHANGED="$(psql_value "SELECT reason IS DISTINCT FROM 'tampered' FROM opencg.access_audit_log WHERE id = $AUDIT_ROW_ID")"
[ "$UNCHANGED" = t ] || fail "access_audit_log row $AUDIT_ROW_ID changed"
pass "UPDATE, DELETE and TRUNCATE rejected; 070_access_audit.sql re-applied with rows intact"

say "Graph lineage tables are append-only"
LINEAGE_ID="$(psql_value "SELECT max(provenance_id) FROM opencg.graph_provenance")"
INPUT_ID="$(psql_value "SELECT max(input_id) FROM opencg.graph_provenance_input")"
[ -n "$LINEAGE_ID" ] && [ -n "$INPUT_ID" ] || fail "no graph lineage rows"
for statement in \
  "UPDATE opencg.graph_provenance SET agent = 'tampered' WHERE provenance_id = $LINEAGE_ID" \
  "DELETE FROM opencg.graph_provenance WHERE provenance_id = $LINEAGE_ID" \
  "TRUNCATE opencg.graph_provenance CASCADE" \
  "UPDATE opencg.graph_provenance_input SET source_uri = 'tampered' WHERE input_id = $INPUT_ID" \
  "DELETE FROM opencg.graph_provenance_input WHERE input_id = $INPUT_ID" \
  "TRUNCATE opencg.graph_provenance_input"; do
  if OUT="$(psql_value "BEGIN; $statement; ROLLBACK;" 2>&1)"; then
    fail "lineage table accepted: $statement"
  fi
  grep -q 'forbidden' <<<"$OUT" || fail "unexpected error for '$statement': $OUT"
done
pass "UPDATE, DELETE and TRUNCATE rejected on graph_provenance and graph_provenance_input"

say "Entity edit log is append-only (add-entity-descriptions)"
# Each statement runs after an INSERT in a transaction that is rolled back, so
# the row triggers have a row to fire on and nothing is left behind.
EDIT_LOG_INSERT="INSERT INTO opencg.entity_edit_log (tenant, entity_id, field, old_value, new_value, principal_id) VALUES ('smoke', '$ENTITY_ID', 'description', 'a', 'b', 'smoke')"
for statement in \
  "UPDATE opencg.entity_edit_log SET new_value = 'tampered'" \
  "DELETE FROM opencg.entity_edit_log WHERE tenant = 'smoke'" \
  "TRUNCATE opencg.entity_edit_log"; do
  if OUT="$(psql_value "BEGIN; $EDIT_LOG_INSERT; $statement; ROLLBACK;" 2>&1)"; then
    fail "entity_edit_log accepted: $statement"
  fi
  grep -q 'forbidden' <<<"$OUT" || fail "unexpected error for '$statement': $OUT"
done
pass "entity_edit_log rejects UPDATE, DELETE and TRUNCATE"

say "Document understandings (add-document-understanding)"
# Every live current-run document has one from the stub (plain prose, at most
# 100 words, no newline, prompt understanding-v1); no chunk has one.
UNDERSTOOD="$(psql_value "
  SELECT count(*) FILTER (WHERE parent_entity_id IS NULL)
         || ' ' || count(*) FILTER (
              WHERE parent_entity_id IS NULL
                AND understanding IS NOT NULL
                AND understanding_meta->>'prompt_version' = 'understanding-v1'
                AND understanding_meta->>'content_hash' = content_hash
                AND strpos(understanding, chr(10)) = 0
                AND array_length(regexp_split_to_array(trim(understanding), '\s+'), 1) <= 100)
         || ' ' || count(*) FILTER (WHERE parent_entity_id IS NOT NULL AND understanding IS NOT NULL)
  FROM opencg.entity
  WHERE source_uri LIKE '${SOURCE_PREFIX}%' AND tombstoned_at IS NULL
")"
read -r DOCS_TOTAL DOCS_UNDERSTOOD CHUNKS_UNDERSTOOD <<<"$UNDERSTOOD"
[ "${DOCS_TOTAL:-0}" -ge 1 ] || fail "no live current-run documents to check understandings on"
[ "$DOCS_UNDERSTOOD" = "$DOCS_TOTAL" ] \
  || fail "$DOCS_UNDERSTOOD of $DOCS_TOTAL current-run documents have a valid understanding"
[ "$CHUNKS_UNDERSTOOD" = 0 ] || fail "$CHUNKS_UNDERSTOOD current-run chunks have an understanding"
UNDERSTAND_TOKENS="$(curl -fsS "$INGESTION_URL/metrics" | metrics_sum opencg_tokens_total 'stage="understand"')"
[ "$(python3 -c 'import sys; print(float(sys.argv[1]) > 0)' "$UNDERSTAND_TOKENS")" = True ] \
  || fail "ingestion /metrics has no opencg_tokens_total{stage=\"understand\"}"
pass "understandings on $DOCS_UNDERSTOOD/$DOCS_TOTAL documents, none on chunks; understand tokens=$UNDERSTAND_TOKENS"

say "Understanding ratings are append-only, scores are 1-5, and 097 re-applies"
DOC_ID="$(psql_value "
  SELECT entity_id FROM opencg.entity
  WHERE source_uri LIKE '${SOURCE_PREFIX}%' AND parent_entity_id IS NULL AND tombstoned_at IS NULL
    AND understanding IS NOT NULL
  ORDER BY source_uri LIMIT 1
")"
[ -n "$DOC_ID" ] || fail "no current-run document with an understanding"
RATING_INSERT="INSERT INTO opencg.understanding_rating (tenant, entity_id, understanding_hash, principal_id, score) VALUES ('smoke', '$DOC_ID', 'smoke', 'smoke', 3)"
for statement in \
  "UPDATE opencg.understanding_rating SET score = 1" \
  "DELETE FROM opencg.understanding_rating WHERE tenant = 'smoke'" \
  "TRUNCATE opencg.understanding_rating"; do
  if OUT="$(psql_value "BEGIN; $RATING_INSERT; $statement; ROLLBACK;" 2>&1)"; then
    fail "understanding_rating accepted: $statement"
  fi
  grep -q 'forbidden' <<<"$OUT" || fail "unexpected error for '$statement': $OUT"
done
RATING_SIX="INSERT INTO opencg.understanding_rating (tenant, entity_id, understanding_hash, principal_id, score) VALUES ('smoke', '$DOC_ID', 'smoke', 'smoke', 6)"
if OUT="$(psql_value "BEGIN; $RATING_SIX; ROLLBACK;" 2>&1)"; then
  fail "understanding_rating accepted a score of 6"
fi
grep -q 'check constraint' <<<"$OUT" || fail "unexpected error for a score of 6: $OUT"
for _ in 1 2; do
  "${COMPOSE[@]}" exec -T postgres \
    sh -c 'psql -v ON_ERROR_STOP=1 --no-psqlrc -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    <"$ROOT/infra/postgres/init/097_document_understanding.sql" >/dev/null \
    || fail "re-applying 097_document_understanding.sql failed"
done
COLUMNS_ONCE="$(psql_value "
  SELECT count(*) FROM information_schema.columns
  WHERE table_schema = 'opencg' AND table_name = 'entity'
    AND column_name IN ('understanding', 'understanding_meta', 'quality_score', 'quality_rating_count')
")"
[ "$COLUMNS_ONCE" = 4 ] || fail "after re-applying 097 the entity has $COLUMNS_ONCE of 4 understanding columns"
pass "understanding_rating rejects UPDATE, DELETE, TRUNCATE and score 6; 097 applied twice"

if oidc; then
  say "Ratings: a reader rates an internal document; the confidential copy is a 404"
  RATE_BODY="$(mktemp)"
  RATE_CODE="$(acurl_as opencg-smoke-reader -s -o "$RATE_BODY" -w '%{http_code}' \
    -X POST "$PIPELINE_URL/entities/$DOC_ID/understanding/rating" \
    -H 'content-type: application/json' -d '{"score": 4, "comment": "smoke rating"}')"
  [ "$RATE_CODE" = 200 ] || fail "reader rating of $DOC_ID returned $RATE_CODE: $(cat "$RATE_BODY")"
  python3 -c '
import json, sys
body = json.load(open(sys.argv[1]))
assert body["my_rating"]["score"] == 4, body
assert body["quality_rating_count"] >= 1 and body["quality_score"] is not None, body
' "$RATE_BODY" || fail "reader rating response is wrong: $(cat "$RATE_BODY")"
  rm -f "$RATE_BODY"
  RATED="$(psql_value "
    SELECT count(*) FROM opencg.understanding_rating
    WHERE entity_id = '$DOC_ID' AND principal_id = '$READER_PRINCIPAL' AND score = 4
  ")"
  [ "${RATED:-0}" -ge 1 ] || fail "no understanding_rating row for $READER_PRINCIPAL on $DOC_ID"
  LEGAL_DOC="$(psql_value "
    SELECT entity_id FROM opencg.entity
    WHERE source_uri LIKE '${LEGAL_PREFIX}%' AND parent_entity_id IS NULL
      AND classification = 'confidential:legal'
    ORDER BY source_uri LIMIT 1
  ")"
  [ -n "$LEGAL_DOC" ] || fail "no confidential:legal document to check the rating route on"
  LEGAL_CODE="$(acurl_as opencg-smoke-reader -s -o /dev/null -w '%{http_code}' \
    -X POST "$PIPELINE_URL/entities/$LEGAL_DOC/understanding/rating" \
    -H 'content-type: application/json' -d '{"score": 1}')"
  [ "$LEGAL_CODE" = 404 ] || fail "reader rating of the confidential:legal $LEGAL_DOC returned $LEGAL_CODE (want 404)"
  LEGAL_RATED="$(psql_value "SELECT count(*) FROM opencg.understanding_rating WHERE entity_id = '$LEGAL_DOC'")"
  [ "$LEGAL_RATED" = 0 ] || fail "a rating was stored for the hidden $LEGAL_DOC"
  pass "reader rated $DOC_ID 4; the confidential:legal $LEGAL_DOC is a 404 with nothing stored"
else
  skip_auth "reader rating + confidential rating 404"
fi

# Required families per service (observability spec). These need no
# Prometheus, Tempo or Grafana, and run even with OTLP export disabled.
# Ingestion serves a multiprocess registry, which only lists families that
# some process has written to, so it is checked for the families a
# successful git run always writes.
say "Verify /metrics on the pipeline, ingestion service and MCP server"
PIPELINE_FAMILIES="opencg_requests_total opencg_stage_latency_seconds opencg_tokens_total opencg_cost_usd_total opencg_cost_unpriced_tokens_total opencg_provider_errors_total opencg_audit_writes_total"
INGESTION_FAMILIES="opencg_ingestion_runs_total opencg_ingestion_documents_total opencg_ingestion_chunks_total opencg_ingestion_run_duration_seconds opencg_tokens_total"
MCP_FAMILIES="opencg_requests_total opencg_stage_latency_seconds"
PIPELINE_METRICS="$(curl -fsS "$PIPELINE_URL/metrics")" || fail "pipeline /metrics unreachable"
INGESTION_METRICS="$(curl -fsS "$INGESTION_URL/metrics")" || fail "ingestion /metrics unreachable"
MCP_METRICS="$(curl -fsS "$MCP_URL/metrics")" || fail "MCP server /metrics unreachable (it must not need the bearer token)"
# shellcheck disable=SC2086 # the family lists are intentionally word-split
MISSING="$(printf '%s' "$PIPELINE_METRICS" | metrics_missing_families $PIPELINE_FAMILIES)"
[ -z "$MISSING" ] || fail "pipeline /metrics lacks: $(echo $MISSING)"
# shellcheck disable=SC2086
MISSING="$(printf '%s' "$INGESTION_METRICS" | metrics_missing_families $INGESTION_FAMILIES)"
[ -z "$MISSING" ] || fail "ingestion /metrics lacks: $(echo $MISSING)"
# shellcheck disable=SC2086
MISSING="$(printf '%s' "$MCP_METRICS" | metrics_missing_families $MCP_FAMILIES)"
[ -z "$MISSING" ] || fail "MCP server /metrics lacks: $(echo $MISSING)"
MCP_STAGE_COUNT="$(printf '%s' "$MCP_METRICS" | metrics_sum opencg_stage_latency_seconds_count 'stage="mcp"')"
[ "$(python3 -c 'import sys; print(float(sys.argv[1]) > 0)' "$MCP_STAGE_COUNT")" = True ] \
  || fail "MCP server has no opencg_stage_latency_seconds{stage=\"mcp\"} observation after a tool call"
SUCCEEDED_RUNS="$(printf '%s' "$INGESTION_METRICS" | metrics_sum opencg_ingestion_runs_total 'connector="git"' 'status="succeeded"')"
[ "$(python3 -c 'import sys; print(float(sys.argv[1]) >= 1)' "$SUCCEEDED_RUNS")" = True ] \
  || fail "ingestion /metrics shows no succeeded git run (CLI runs must reach the server's registry)"
INGEST_EMBED_AFTER="$(printf '%s' "$INGESTION_METRICS" | metrics_sum opencg_tokens_total 'stage="ingest_embed"')"
[ "$(python3 -c 'import sys; print(float(sys.argv[2]) > float(sys.argv[1]))' \
  "$INGEST_EMBED_BEFORE" "$INGEST_EMBED_AFTER")" = True ] \
  || fail "ingest_embed tokens did not increase ($INGEST_EMBED_BEFORE -> $INGEST_EMBED_AFTER)"
pass "required metric families present on all three services"
pass "ingest_embed tokens increased: $INGEST_EMBED_BEFORE -> $INGEST_EMBED_AFTER"

OTEL_ENDPOINT="$("${COMPOSE[@]}" exec -T ingestion sh -c \
  'printf "%s" "${OTEL_EXPORTER_OTLP_ENDPOINT:-http://otel-collector:4318}"')"
OTEL_ENDPOINT_NORMALIZED="$(printf '%s' "$OTEL_ENDPOINT" | tr '[:upper:]' '[:lower:]')"
case "$OTEL_ENDPOINT_NORMALIZED" in
  ""|none|off|disabled)
    say "Telemetry verification"
    pass "telemetry verification skipped because OTLP export is explicitly disabled"
    ;;
  *)
    say "Verify current smoke spans reached the collector"
    FOUND_SPANS=false
    for _ in $(seq 1 20); do
      OTEL_LOGS="$("${COMPOSE[@]}" logs --since "$SMOKE_STARTED_AT" otel-collector 2>&1 || true)"
      if grep -q 'service.name.*opencg-ingestion' <<<"$OTEL_LOGS" \
        && grep -q 'pipeline.graph_extract_code' <<<"$OTEL_LOGS" \
        && grep -q 'pipeline.graph_extract_text' <<<"$OTEL_LOGS" \
        && grep -q 'tokens_in' <<<"$OTEL_LOGS"; then
        FOUND_SPANS=true
        break
      fi
      sleep 1
    done
    [ "$FOUND_SPANS" = true ] || fail "collector did not expose expected ingestion/extraction spans"
    pass "collector received code/text extraction spans with token attributes"
    ;;
esac

# Durable run history. The CLI ingests above are not recorded as runs, so two
# runs start over HTTP: one over a fixture copy, and one over a missing path
# that fails at the clone (a second run, so a one-run page has a next_before on
# a fresh volume). An HTTP run uses the service's own chat settings, so
# ingestion runs on the chat stub (the e2e overlay) until the restart puts it
# back. Recreating ingestion empties its multiprocess metrics, so this comes
# after the /metrics checks. The copy's catalogue rows go with the next prune.
say "Durable run history: start two git runs over HTTP"
STUB_COMPOSE=("${COMPOSE[@]}")
if [ "${OPENCG_E2E:-0}" != "1" ]; then
  STUB_COMPOSE+=(-f "$ROOT/infra/compose/docker-compose.e2e.yml")
fi
INGESTION_ON_STUB=1
"${STUB_COMPOSE[@]}" up -d --wait --no-deps ingestion || fail "could not recreate ingestion on the chat stub"
fixture_create "$RUNS_RUN_ID" stub || fail "could not create the $RUNS_RUN_ID fixture copy"
# start_git_run REPO_URL: POST /ingestion/git/run as the smoke account; print the run ID.
start_git_run() {
  acurl -fsS -X POST "$PIPELINE_URL/ingestion/git/run" \
    -H 'content-type: application/json' -d "{\"repo_url\": \"$1\"}" | python3 -c '
import json, re, sys
run_id = json.load(sys.stdin)["run_id"]
assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", run_id), run_id
print(run_id)
'
}
# recorded_run RUN_ID: the run as GET /ingestion/runs/recent lists it,
# status|parents|chunks|tombstoned|embed_errors|has_error; fails when unlisted.
recorded_run() {
  acurl -fsS "$PIPELINE_URL/ingestion/runs/recent" | python3 -c '
import json, sys
run = next((r for r in json.load(sys.stdin) if r["run_id"] == sys.argv[1]), None)
if run is None:
    raise SystemExit(1)
fields = [run[k] for k in ("status", "parents", "chunks", "tombstoned", "embed_errors")]
print("|".join(str(f) for f in fields + [bool(run["error"])]))
' "$1"
}
runs_finished() {
  DURABLE_OK="$(recorded_run "$DURABLE_OK_ID")" || return 1
  DURABLE_MISSING="$(recorded_run "$DURABLE_MISSING_ID")" || return 1
  case "${DURABLE_OK%%|*} ${DURABLE_MISSING%%|*}" in
    *queued* | *running*) return 1 ;;
  esac
}
RUNS_REPO="$(fixture_dir "$RUNS_RUN_ID")"
DURABLE_OK_ID="$(start_git_run "$RUNS_REPO")" || fail "POST /ingestion/git/run over $RUNS_REPO failed"
DURABLE_RUN_IDS="'$DURABLE_OK_ID'"
DURABLE_MISSING_ID="$(start_git_run "$RUNS_REPO-missing")" || fail "POST /ingestion/git/run over $RUNS_REPO-missing failed"
DURABLE_RUN_IDS="$DURABLE_RUN_IDS, '$DURABLE_MISSING_ID'"
DURABLE_OK=""
DURABLE_MISSING=""
wait_until "$SMOKE_INGEST_TIMEOUT_SECONDS" runs_finished \
  || fail "the HTTP runs did not finish within ${SMOKE_INGEST_TIMEOUT_SECONDS}s: $DURABLE_OK_ID=${DURABLE_OK:-unlisted} $DURABLE_MISSING_ID=${DURABLE_MISSING:-unlisted}"
IFS='|' read -r OK_STATUS OK_PARENTS OK_CHUNKS _ <<<"$DURABLE_OK"
[ "$OK_STATUS" = succeeded ] && [[ "$OK_PARENTS" =~ ^[1-9][0-9]*$ ]] && [[ "$OK_CHUNKS" =~ ^[1-9][0-9]*$ ]] \
  || fail "run $DURABLE_OK_ID over $RUNS_REPO ended as $DURABLE_OK (want succeeded with parents and chunks)"
[ "${DURABLE_MISSING%%|*}" = failed ] && [ "${DURABLE_MISSING##*|}" = True ] \
  || fail "run $DURABLE_MISSING_ID over a missing path ended as $DURABLE_MISSING (want failed with an error)"
pass "run $DURABLE_OK_ID succeeded (parents=$OK_PARENTS chunks=$OK_CHUNKS); run $DURABLE_MISSING_ID over a missing path failed with an error"

say "Durable run history: the runs survive an ingestion restart"
"${COMPOSE[@]}" up -d --wait --no-deps --force-recreate ingestion || fail "could not restart ingestion"
INGESTION_ON_STUB=0
wait_until 60 sh -c "curl -fsS '$INGESTION_URL/readyz' >/dev/null 2>&1" \
  || fail "ingestion /readyz is not ready within 60s of the restart"
AFTER_OK="$(recorded_run "$DURABLE_OK_ID")" \
  || fail "after the restart GET /ingestion/runs/recent no longer lists $DURABLE_OK_ID"
AFTER_MISSING="$(recorded_run "$DURABLE_MISSING_ID")" \
  || fail "after the restart GET /ingestion/runs/recent no longer lists $DURABLE_MISSING_ID"
[ "$AFTER_OK" = "$DURABLE_OK" ] || fail "after the restart run $DURABLE_OK_ID reads $AFTER_OK (was $DURABLE_OK)"
[ "$AFTER_MISSING" = "$DURABLE_MISSING" ] \
  || fail "after the restart run $DURABLE_MISSING_ID reads $AFTER_MISSING (was $DURABLE_MISSING)"
pass "ingestion recreated and ready; /ingestion/runs/recent still lists both runs with their status and counts ($AFTER_OK)"

say "Durable run history: GET /ingestion/runs pages with next_before"
PAGE_ONE="$(acurl -fsS "$PIPELINE_URL/ingestion/runs?limit=1")" || fail "GET /ingestion/runs?limit=1 failed"
NEXT_BEFORE="$(printf '%s' "$PAGE_ONE" | python3 -c '
import json, sys
page = json.load(sys.stdin)
assert len(page["runs"]) == 1 and page["next_before"], page
print(page["next_before"])
')" || fail "GET /ingestion/runs?limit=1 did not return one run and a next_before: $PAGE_ONE"
PAGE_TWO="$(acurl -fsS -G "$PIPELINE_URL/ingestion/runs" \
  --data-urlencode limit=1 --data-urlencode "before=$NEXT_BEFORE")" \
  || fail "GET /ingestion/runs?limit=1&before=<next_before> failed"
python3 -c '
import json, sys
one, two = json.loads(sys.argv[1]), json.loads(sys.argv[2])
assert len(two["runs"]) == 1, two
assert two["runs"][0]["run_id"] != one["runs"][0]["run_id"], (one, two)
' "$PAGE_ONE" "$PAGE_TWO" || fail "the page after next_before is wrong: $PAGE_TWO"
psql_value "DELETE FROM opencg.ingestion_run WHERE run_id IN ($DURABLE_RUN_IDS)" >/dev/null \
  || fail "could not delete the smoke's ingestion_run rows"
DURABLE_RUN_IDS=""
pass "limit=1 returns one run and a next_before, and the next page holds an older run; the smoke's two run rows are deleted"

if [ "$SMOKE_OBS" = "1" ]; then
  say "Observability: Tempo ready"
  wait_until "$SMOKE_OBS_WAIT_SECONDS" sh -c "curl -fsS '$TEMPO_URL/ready' >/dev/null 2>&1" \
    || fail "Tempo not ready at $TEMPO_URL/ready within ${SMOKE_OBS_WAIT_SECONDS}s"
  pass "Tempo is ready"

  say "Observability: Loki ready"
  wait_until "$SMOKE_OBS_WAIT_SECONDS" sh -c "curl -fsS '$LOKI_URL/ready' >/dev/null 2>&1" \
    || fail "Loki not ready at $LOKI_URL/ready within ${SMOKE_OBS_WAIT_SECONDS}s"
  pass "Loki is ready"

  say "Observability: Alertmanager ready"
  wait_until "$SMOKE_OBS_WAIT_SECONDS" sh -c "curl -fsS '$ALERTMANAGER_URL/-/ready' >/dev/null 2>&1" \
    || fail "Alertmanager not ready at $ALERTMANAGER_URL/-/ready within ${SMOKE_OBS_WAIT_SECONDS}s"
  pass "Alertmanager is ready"

  say "Observability: Prometheus targets up"
  PROM_JOBS="pipeline ingestion mcp-server projector otel-collector loki alertmanager enrichment-worker"
  targets_up() {
    # shellcheck disable=SC2086
    TARGETS_DOWN="$(prom_targets_down "$PROMETHEUS_URL" $PROM_JOBS)"
    [ -z "$TARGETS_DOWN" ]
  }
  TARGETS_DOWN=""
  wait_until "$SMOKE_OBS_WAIT_SECONDS" targets_up \
    || fail "Prometheus targets not up within ${SMOKE_OBS_WAIT_SECONDS}s: $(echo $TARGETS_DOWN)"
  pass "Prometheus targets up: $PROM_JOBS"

  # A fresh Prometheus cannot see an increase in its first sample of a
  # series. Earlier smoke stages already made retrievals, so wait until
  # Prometheus holds a sample of the pipeline's retrieval token series, then
  # make the traced MCP call (which spends embedding tokens) and compare.
  TOKENS_QUERY='sum(opencg_tokens_total{job="pipeline",stage="hybrid_retrieval"})'
  TOKENS_BEFORE=""
  tokens_scraped() {
    TOKENS_BEFORE="$(prom_scalar "$PROMETHEUS_URL" "$TOKENS_QUERY")"
    [ -n "$TOKENS_BEFORE" ]
  }
  wait_until "$SMOKE_OBS_WAIT_SECONDS" tokens_scraped \
    || fail "Prometheus has no pipeline retrieval token sample within ${SMOKE_OBS_WAIT_SECONDS}s"

  say "Observability: traced MCP call"
  OBS_CORRELATION_ID="$(mcp_retrieve "$MCP_URL/mcp" "amber-context protocol $RUN_TOKEN")" \
    || fail "MCP retrieve_for_context call failed"
  pass "MCP retrieve_for_context correlation_id $OBS_CORRELATION_ID"

  say "Observability: token and cost series in Prometheus"
  tokens_increased() {
    local value
    value="$(prom_scalar "$PROMETHEUS_URL" "$TOKENS_QUERY")"
    [ -n "$value" ] && python3 -c 'import sys; raise SystemExit(0 if float(sys.argv[1]) > float(sys.argv[2]) else 1)' "$value" "$TOKENS_BEFORE"
  }
  wait_until "$SMOKE_OBS_WAIT_SECONDS" tokens_increased \
    || fail "Prometheus shows no increase in opencg_tokens_total within ${SMOKE_OBS_WAIT_SECONDS}s"
  COST_SERIES="$(prom_scalar "$PROMETHEUS_URL" 'count(opencg_cost_usd_total)')"
  [ -n "$COST_SERIES" ] || fail "Prometheus has no opencg_cost_usd_total series"
  pass "opencg_tokens_total increased past $TOKENS_BEFORE; $COST_SERIES opencg_cost_usd_total series present"

  say "Observability: one connected trace in Tempo"
  TRACE_SPANS="mcp.retrieve_for_context pipeline.retrieve pipeline.identity pipeline.hybrid_retrieval pipeline.assemble model.embed"
  trace_found() {
    # shellcheck disable=SC2086
    TRACE_RESULT="$(tempo_trace_check "$TEMPO_URL" "$OBS_CORRELATION_ID" $TRACE_SPANS)"
    case "$TRACE_RESULT" in ok\ *) return 0 ;; *) return 1 ;; esac
  }
  TRACE_RESULT=""
  wait_until "$SMOKE_OBS_WAIT_SECONDS" trace_found \
    || fail "Tempo trace for correlation_id $OBS_CORRELATION_ID not complete: ${TRACE_RESULT:-no result}"
  pass "Tempo trace ${TRACE_RESULT#ok } has $TRACE_SPANS, one trace_id, correlation_id on every span"
  OBS_TRACE_ID="${TRACE_RESULT#ok }"
  OBS_TRACE_ID="${OBS_TRACE_ID%% *}"

  say "Observability: the call's log lines in Loki carry its trace"
  logs_found() {
    LOGS_RESULT="$(loki_call_check "$LOKI_URL" "$OBS_CORRELATION_ID" "$OBS_TRACE_ID" "$SMOKE_START_NS")"
    case "$LOGS_RESULT" in ok\ *) return 0 ;; *) return 1 ;; esac
  }
  LOGS_RESULT=""
  wait_until "$SMOKE_OBS_WAIT_SECONDS" logs_found \
    || fail "Loki lines for correlation_id $OBS_CORRELATION_ID: ${LOGS_RESULT:-no result}"
  pass "Loki has ${LOGS_RESULT#ok } lines from opencg-mcp-server and opencg-pipeline with trace_id $OBS_TRACE_ID"

  say "Observability: every service ships logs to Loki"
  for service in opencg-pipeline opencg-ingestion opencg-mcp-server; do
    wait_until "$SMOKE_OBS_WAIT_SECONDS" loki_has_lines "$LOKI_URL" "$service" "$SMOKE_START_NS" \
      || fail "Loki has no $service lines since the smoke started"
  done
  # The admin UI logs a line when it starts and the smoke makes no admin UI
  # calls, so look back to its container's start, within Loki's 72 h retention.
  ADMIN_UI_STARTED_NS="$(docker inspect -f '{{.State.StartedAt}}' "$("${COMPOSE[@]}" ps -q admin-ui)" 2>/dev/null \
    | python3 -c '
import datetime, sys
raw = sys.stdin.read().strip()
# Whole seconds are enough, and Python before 3.11 rejects trimmed fractions.
try:
    started = datetime.datetime.fromisoformat(raw[:19] + "+00:00")
except ValueError:
    raise SystemExit(0)
print(int(started.timestamp()) * 1_000_000_000)
')"
  [ -n "$ADMIN_UI_STARTED_NS" ] || fail "could not read the admin UI container's start time"
  RETENTION_START_NS="$(( $(date +%s) - 72 * 3600 ))000000000"
  if [ "$ADMIN_UI_STARTED_NS" -lt "$RETENTION_START_NS" ]; then
    printf '\e[33m○ skipped: the admin UI container started more than 72 h ago, beyond Loki retention\e[0m\n'
    pass "Loki has lines from opencg-pipeline, opencg-ingestion and opencg-mcp-server (admin UI skipped)"
  else
    wait_until "$SMOKE_OBS_WAIT_SECONDS" loki_has_lines "$LOKI_URL" opencg-admin-ui "$ADMIN_UI_STARTED_NS" \
      || fail "Loki has no opencg-admin-ui lines since its container started"
    pass "Loki has lines from opencg-pipeline, opencg-ingestion, opencg-mcp-server and opencg-admin-ui"
  fi

  say "Observability: logs carry no query text or bearer token"
  LEAK_RESULT="$(loki_leak_check "$LOKI_URL" "$SMOKE_START_NS" "amber-context protocol")"
  case "$LEAK_RESULT" in
    ok\ *) pass "log redaction: none of ${LEAK_RESULT#ok } Loki lines holds the query text or a bearer token" ;;
    *) fail "log redaction: $LEAK_RESULT" ;;
  esac

  say "Observability: Grafana dashboards"
  GRAFANA_PASSWORD="$(cfg OPENCG__GRAFANA__ADMIN_PASSWORD admin)"
  wait_until "$SMOKE_OBS_WAIT_SECONDS" sh -c "curl -fsS '$GRAFANA_URL/api/health' >/dev/null 2>&1" \
    || fail "Grafana not healthy at $GRAFANA_URL within ${SMOKE_OBS_WAIT_SECONDS}s"
  EXPECTED_UIDS="$(python3 -c '
import json, pathlib, sys
print(" ".join(sorted(json.loads(p.read_text())["uid"] for p in pathlib.Path(sys.argv[1]).glob("*.json"))))
' "$ROOT/infra/grafana/dashboards")"
  dashboards_listed() {
    GRAFANA_UIDS="$(curl -fsS -u "admin:$GRAFANA_PASSWORD" \
      "$GRAFANA_URL/api/search?folderUIDs=opencg&type=dash-db" 2>/dev/null | python3 -c '
import json, sys
try:
    items = json.load(sys.stdin)
except Exception:
    items = []
print(" ".join(sorted(i["uid"] for i in items if i.get("folderTitle") == "openCG")))
')"
    [ "$GRAFANA_UIDS" = "$EXPECTED_UIDS" ]
  }
  GRAFANA_UIDS=""
  wait_until "$SMOKE_OBS_WAIT_SECONDS" dashboards_listed \
    || fail "Grafana openCG folder lists [$GRAFANA_UIDS], expected [$EXPECTED_UIDS]"
  pass "Grafana lists every dashboard in the openCG folder: $EXPECTED_UIDS"

  say "Observability: Grafana refuses anonymous access"
  ANON_SEARCH="$(http_code "$GRAFANA_URL/api/search?folderUIDs=opencg")"
  ANON_DASHBOARD="$(http_code "$GRAFANA_URL/api/dashboards/uid/opencg-requests")"
  [ "$ANON_SEARCH" = 401 ] && [ "$ANON_DASHBOARD" = 401 ] \
    || fail "Grafana answered unauthenticated requests with $ANON_SEARCH / $ANON_DASHBOARD (want 401)"
  pass "Grafana returns 401 without credentials"

  say "Observability: Grafana Loki datasource and trace links"
  WIRING_RESULT="$(grafana_loki_wiring_check "$GRAFANA_URL" "$GRAFANA_PASSWORD")"
  [ "$WIRING_RESULT" = ok ] || fail "Grafana Loki wiring: $WIRING_RESULT"
  pass "Grafana links Loki lines to Tempo traces and Tempo traces to Loki lines"

  say "Observability: Prometheus alert rules, Alertmanager and watchdog"
  RULES_RESULT=""
  rules_loaded() {
    RULES_RESULT="$(prom_rule_group_check "$PROMETHEUS_URL" opencg 8)"
    case "$RULES_RESULT" in ok\ *) return 0 ;; *) return 1 ;; esac
  }
  wait_until "$SMOKE_OBS_WAIT_SECONDS" rules_loaded \
    || fail "Prometheus rules check failed: ${RULES_RESULT:-no result}"
  AM_ACTIVE=""
  am_active() {
    AM_ACTIVE="$(prom_alertmanagers_check "$PROMETHEUS_URL")"
    case "$AM_ACTIVE" in ok\ *) return 0 ;; *) return 1 ;; esac
  }
  wait_until "$SMOKE_OBS_WAIT_SECONDS" am_active \
    || fail "Prometheus alertmanagers check failed: ${AM_ACTIVE:-no result}"
  WATCHDOG_RESULT=""
  watchdog_active() {
    WATCHDOG_RESULT="$(am_watchdog_check "$ALERTMANAGER_URL")"
    [ "$WATCHDOG_RESULT" = ok ]
  }
  wait_until "$SMOKE_OBS_WAIT_SECONDS" watchdog_active \
    || fail "Alertmanager watchdog check failed: ${WATCHDOG_RESULT:-no result}"
  pass "Prometheus loaded ${RULES_RESULT#ok } healthy opencg rules, ${AM_ACTIVE#ok } active Alertmanager, watchdog firing"

  say "Observability: alerts carry no query text or bearer token"
  AM_LEAK_RESULT="$(am_leak_check "$ALERTMANAGER_URL" "amber-context protocol")"
  case "$AM_LEAK_RESULT" in
    ok\ *) pass "alert content check: none of ${AM_LEAK_RESULT#ok } active alert(s) holds query text or a bearer token" ;;
    *) fail "alert content check: $AM_LEAK_RESULT" ;;
  esac

  say "Observability: Grafana Alertmanager datasource"
  AM_DS_RESULT="$(grafana_alertmanager_check "$GRAFANA_URL" "$GRAFANA_PASSWORD")"
  [ "$AM_DS_RESULT" = ok ] || fail "Grafana Alertmanager datasource: $AM_DS_RESULT"
  pass "Grafana provisions opencg-alertmanager pointing at Alertmanager"
fi

TOTAL_SECONDS=$((SECONDS - START_SECONDS))
[ "$TOTAL_SECONDS" -le "$SMOKE_TIMEOUT_SECONDS" ] || fail "smoke exceeded overall deadline"
if [ "$SMOKE_OBS" = "1" ]; then
  say "Observability smoke PASSED"
else
  say "Smoke test PASSED"
fi
if [ "${#SKIPPED_AUTH[@]}" -gt 0 ]; then
  printf 'auth stages skipped (OPENCG_TEST_AUTH_MODE=none): %s\n' "${#SKIPPED_AUTH[@]}"
  printf '  - %s\n' "${SKIPPED_AUTH[@]}"
fi
printf 'run_id=%s mode=%s auth=%s parents=%s chunks=%s duration=%ss\n' \
  "$RUN_ID" "$SMOKE_CHAT_MODE" "$TEST_AUTH_MODE" "$PARENTS" "$CHUNKS" "$TOTAL_SECONDS"
