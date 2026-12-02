# Shared helpers for tests/smoke/run.sh and tests/smoke/fixture.sh. Source it;
# don't execute it. Sets ROOT and COMPOSE.
#
# OPENCG_TEST_AUTH_MODE (default `oidc`) picks the auth path the stack runs
# under for smoke and e2e, whatever .env says (design D13): `oidc` adds the
# infra/compose/docker-compose.oidc.yml overlay and the `idp` profile (bundled
# Keycloak) and the helpers below fetch client-credentials tokens; `none` forces
# the open single-user mode (no Keycloak) for quick local runs.
#
# Set OPENCG_E2E=1 to add the e2e overlay on top of the smoke overlay (see
# infra/compose/docker-compose.e2e.yml). Set SMOKE_OBS=1 (what `make smoke-obs`
# does) to add the OPTIONAL observability overlay (Prometheus, Tempo, Grafana;
# infra/compose/docker-compose.observability.yml). OPENCG_ROOT points the
# helpers at another checkout's compose files and .env.

ROOT="${OPENCG_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"

# Read a setting from the environment, else from $ROOT/.env, else a default.
# Keeps host ports in step with the compose file's OPENCG__*__HOST_PORT values.
cfg() {
  local key="$1" default="$2" value="${!1:-}"
  if [ -z "$value" ] && [ -f "$ROOT/.env" ]; then
    value="$(sed -n "s/^${key}=//p" "$ROOT/.env" | tail -n 1)"
  fi
  printf '%s' "${value:-$default}"
}

# The smoke overlay adds the chat stub and mounts the fixture into ingestion;
# it is never part of the default `make up-d` stack.
COMPOSE=(
  docker compose
  -f "$ROOT/infra/compose/docker-compose.yml"
  -f "$ROOT/infra/compose/docker-compose.smoke.yml"
)
TEST_AUTH_MODE="${OPENCG_TEST_AUTH_MODE:-oidc}"
case "$TEST_AUTH_MODE" in
  oidc | none) ;;
  *)
    echo "OPENCG_TEST_AUTH_MODE must be 'oidc' or 'none' (got '$TEST_AUTH_MODE')" >&2
    exit 2
    ;;
esac
if [ "$TEST_AUTH_MODE" = "oidc" ]; then
  COMPOSE+=(-f "$ROOT/infra/compose/docker-compose.oidc.yml")
else
  # The base compose file reads the mode from the shell first, then .env.
  export OPENCG__AUTH__MODE=none
fi
if [ "${OPENCG_E2E:-0}" = "1" ]; then
  COMPOSE+=(-f "$ROOT/infra/compose/docker-compose.e2e.yml")
fi
if [ "${SMOKE_OBS:-0}" = "1" ]; then
  COMPOSE+=(-f "$ROOT/infra/compose/docker-compose.observability.yml")
fi
COMPOSE+=(--env-file "$ROOT/.env" --profile dev)
if [ "$TEST_AUTH_MODE" = "oidc" ]; then
  COMPOSE+=(--profile idp)
fi

# The services the overlays touch. Bringing all of them up (not just ingestion)
# recreates every openCG service whose auth settings changed.
OVERLAY_SERVICES=(smoke-chat pipeline ingestion mcp-server admin-ui)
if [ "$TEST_AUTH_MODE" = "oidc" ]; then
  OVERLAY_SERVICES+=(keycloak)
fi

# Host-published service URLs, shared by run.sh and fixture.sh.
PIPELINE_URL="${PIPELINE_URL:-http://localhost:$(cfg OPENCG__PIPELINE__HOST_PORT 8000)}"
QDRANT_URL="${QDRANT_URL:-http://localhost:$(cfg OPENCG__QDRANT__HOST_PORT 6333)}"

# psql_value SQL: run one statement in Postgres, print rows (tA, "|"). Fails
# when psql or the exec fails, whatever the caller's pipefail setting.
psql_value() {
  local out
  # Credentials come from the container's own POSTGRES_* environment.
  out="$("${COMPOSE[@]}" exec -T postgres \
    sh -c 'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -F "|" -c "$1"' sh "$1" </dev/null)" \
    || return
  printf '%s\n' "${out//$'\r'/}"
}

# ---------------------------------------------------------------------------
# Tokens (oidc mode). Client-credentials grant against the bundled Keycloak's
# host-published port; the token's `iss` is the public issuer the services
# expect. Secrets come from the environment or .env and are never printed.
# ---------------------------------------------------------------------------

KEYCLOAK_URL="${KEYCLOAK_URL:-$(cfg OPENCG__KEYCLOAK__PUBLIC_URL "http://localhost:$(cfg OPENCG__KEYCLOAK__HOST_PORT 8380)")}"
OIDC_ISSUER="$KEYCLOAK_URL/realms/opencg"
# Header files (one per client), so tokens never appear on a command line.
AUTH_HEADER_DIR=""
# Keycloak's dev realm issues 300 s access tokens; refetch well before expiry.
TOKEN_MAX_AGE_SECONDS="${TOKEN_MAX_AGE_SECONDS:-200}"

# client_secret_var CLIENT_ID: the variable that holds the client's secret.
client_secret_var() {
  case "$1" in
    opencg-smoke) echo OPENCG__SMOKE__CLIENT_SECRET ;;
    opencg-smoke-reader) echo OPENCG__SMOKE_READER__CLIENT_SECRET ;;
    opencg-smoke-legal) echo OPENCG__SMOKE_LEGAL__CLIENT_SECRET ;;
    *) return 1 ;;
  esac
}

# fetch_token CLIENT_ID: print an access token from the client-credentials grant.
fetch_token() {
  local client="$1" var secret
  var="$(client_secret_var "$client")" || { echo "unknown smoke client $client" >&2; return 2; }
  secret="$(cfg "$var" "")"
  [ -n "$secret" ] || { echo "$var is not set (environment or .env)" >&2; return 2; }
  curl -fsS --max-time 15 -X POST "$OIDC_ISSUER/protocol/openid-connect/token" \
    --data-urlencode grant_type=client_credentials \
    --data-urlencode "client_id=$client" \
    --data-urlencode "client_secret=$secret" \
    | python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])'
}

# auth_header_file CLIENT_ID: path of a curl header file (`-H @file`) holding a
# fresh bearer token for CLIENT_ID; fetched on first use and when older than
# TOKEN_MAX_AGE_SECONDS. Only valid in oidc mode.
auth_header_file() {
  local client="$1" file token now
  [ -n "$AUTH_HEADER_DIR" ] || { echo "auth_init has not run" >&2; return 1; }
  file="$AUTH_HEADER_DIR/$client.header"
  now="$(date +%s)"
  if [ ! -s "$file" ] || [ $((now - $(cat "$file.at" 2>/dev/null || echo 0))) -ge "$TOKEN_MAX_AGE_SECONDS" ]; then
    token="$(fetch_token "$client")" || return 1
    [ -n "$token" ] || return 1
    (umask 077 && printf 'authorization: Bearer %s\n' "$token" >"$file")
    printf '%s' "$now" >"$file.at"
  fi
  printf '%s' "$file"
}

# bearer_token CLIENT_ID: print the cached token (for clients that cannot read a
# header file). Never echo the result to the terminal.
bearer_token() {
  local file
  file="$(auth_header_file "$1")" || return 1
  sed -n 's/^authorization: Bearer //p' "$file"
}

# auth_init: create the header-file directory. Call it once from the top-level
# shell (not inside $(...)), so every later subshell shares the token cache.
auth_init() {
  if [ -z "$AUTH_HEADER_DIR" ]; then
    # Under $TMPDIR explicitly: macOS mktemp -d ignores it without a template.
    AUTH_HEADER_DIR="$(mktemp -d "${TMPDIR:-/tmp}/opencg-smoke-auth.XXXXXX")"
    chmod 700 "$AUTH_HEADER_DIR"
  fi
}

auth_cleanup() {
  if [ -n "$AUTH_HEADER_DIR" ]; then
    rm -rf "$AUTH_HEADER_DIR"
  fi
}

# acurl_as CLIENT_ID CURL_ARGS...: curl with CLIENT_ID's bearer token in oidc
# mode, plain curl in none mode.
acurl_as() {
  local client="$1" file
  shift
  if [ "$TEST_AUTH_MODE" = "oidc" ]; then
    file="$(auth_header_file "$client")" || { echo "no token for $client" >&2; return 1; }
    curl -H "@$file" "$@"
  else
    curl "$@"
  fi
}

# acurl CURL_ARGS...: curl as the main smoke service account (admin, reader).
acurl() { acurl_as opencg-smoke "$@"; }

# A fixture named after RUN_ID lives at /tmp/opencg-smoke-<RUN_ID> inside the
# ingestion container, and every entity it produces has this source_uri prefix.
fixture_dir() { printf '/tmp/opencg-smoke-%s' "$1"; }
fixture_prefix() { printf 'git://opencg-smoke-%s/' "$1"; }

# fixture_token ID: the copy's run token, one word that only this copy's text
# and queries carry: `smk` + the ID folded to lowercase, keeping only letters
# and digits (so the text search can't split it on hyphens). Match it as a
# whole word: one copy's token can start another's (smk…4242, smk…4242legal).
fixture_token() {
  printf 'smk%s' "$(printf '%s' "$1" | LC_ALL=C tr '[:upper:]' '[:lower:]' | LC_ALL=C tr -cd 'a-z0-9')"
}

# fixture_create RUN_ID [stub|cloud]: copy the committed fixture, stamp the run
# ID (the chat stub derives run-unique concept names from it) and the run token
# (every chunk carries it) into it, and commit.
# The fixture files fixture_create stamps: every file in the committed fixture
# (services/ingestion/tests/test_smoke_fixture_chunks.py reads this line and
# checks it against the fixture directory).
SMOKE_FIXTURE_STAMPED="README.md context_tools.py"

fixture_create() {
  local run_id="$1" mode="${2:-stub}"
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    destination=$1
    run_id=$2
    token=$4
    rm -rf "$destination"
    cp -R /opt/opencg/smoke-fixture "$destination"
    for file in $5; do
      sed -i -e "s/SMOKE_RUN_ID/$run_id/g" -e "s/SMOKE_RUN_TOKEN/$token/g" "$destination/$file"
    done
    if [ "$3" = "cloud" ]; then
      rm -f "$destination/context_tools.py"
    fi
    git -C "$destination" init -q
    git -C "$destination" config user.name "openCG Smoke"
    git -C "$destination" config user.email "smoke@localhost"
    git -C "$destination" add .
    git -C "$destination" commit -qm "smoke fixture"
  ' sh "$(fixture_dir "$run_id")" "$run_id" "$mode" "$(fixture_token "$run_id")" "$SMOKE_FIXTURE_STAMPED"
}

# fixture_ingest RUN_ID [stub|cloud] [CLASSIFICATION]: ingest the fixture with
# the CLI. Stub mode points extraction at the compose-internal chat stub; cloud
# mode uses the ingestion container's configured provider with tighter bounds.
# CLASSIFICATION (default `internal`) is stamped on every entity of the run.
fixture_ingest() {
  local run_id="$1" mode="${2:-stub}" classification="${3:-internal}"
  local args=(exec -T)
  local max_documents max_chunks
  if [ "$mode" = "stub" ]; then
    args+=(
      -e OPENCG__PROVIDERS__CHAT__BASE_URL=http://smoke-chat:11434
      -e OPENCG__PROVIDERS__CHAT__PROVIDER=ollama
      -e OPENCG__PROVIDERS__CHAT__MODEL=smoke-chat
      -e OPENCG__PROVIDERS__CHAT__API_KEY=
    )
    max_documents=10
    max_chunks=20
  else
    max_documents=1
    max_chunks=2
  fi
  "${COMPOSE[@]}" "${args[@]}" ingestion \
    uv run --package opencg-ingestion \
    python -m opencg_ingestion.cli git "$(fixture_dir "$run_id")" \
    --max-documents "$max_documents" \
    --max-chunks "$max_chunks" \
    --classification "$classification"
}

# fixture_add_phrase RUN_ID: append a privileged-legal line carrying the copy's
# run token to the fixture's README and commit, for the confidential:legal copy.
fixture_add_phrase() {
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    printf "\nPrivileged legal matter %s: settlement terms are restricted.\n" "$2" >>"$1/README.md"
    git -C "$1" add README.md
    git -C "$1" commit -qm "legal phrase"
  ' sh "$(fixture_dir "$1")" "$(fixture_token "$1")"
}

# fixture_remove RUN_ID: delete the fixture copy (catalogue rows stay; every
# assertion is scoped to the run's source_uri prefix). Best effort, for traps;
# the prune removes directories itself and fails if it can't.
fixture_remove() {
  "${COMPOSE[@]}" exec -T ingestion rm -rf "$(fixture_dir "$1")" >/dev/null 2>&1 || true
}

# ---------------------------------------------------------------------------
# Prune earlier fixture copies (isolate-smoke-fixtures, design D2-D4).
#
# fixture_prune [KEEP_ID...]: tombstone, through the pipeline API, what earlier
# git://opencg-smoke-<id>/ copies left behind, and delete their Qdrant points.
# A copy is pruned when it still has work (a live entity, a live chat-stub
# concept named after its ID, or a live edge at one of those concepts) and it
# is finished: its directory is gone from the ingestion container, or its newest
# entity is older than SMOKE_PRUNE_MAX_AGE_SECONDS. Per copy, in order: edges,
# stub concepts, Qdrant points, the directory of an age-pruned copy, entities.
# Entities go last so a stopped prune selects the copy again. Safe to rerun.
# ---------------------------------------------------------------------------

SMOKE_PRUNE_MAX_AGE_SECONDS="${SMOKE_PRUNE_MAX_AGE_SECONDS:-7200}"
PRUNE_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/prune.py"
PRUNE_COPIES_PER_ROUND=25 # copies pruned together, step by step
PRUNE_CALLS_PER_BATCH=200 # API calls per prune.py run (one fresh token each)
PRUNE_TENANT=""
PRUNE_COLLECTION=""
PRUNE_AUTH_MODE=""

# _prune_settings: tenant and Qdrant collection prefix from the running
# pipeline's load_config(), and its auth mode from OPENCG__AUTH__MODE (default
# none, as the pipeline reads it). OPENCG_TEST_AUTH_MODE is deliberately ignored.
_prune_settings() {
  local out
  out="$("${COMPOSE[@]}" exec -T pipeline uv run --package opencg-pipeline python -c '
import os
from opencg_shared.config import load_config
cfg = load_config()
print(cfg.tenant)
print(cfg.qdrant.collection_prefix)
print((os.environ.get("OPENCG__AUTH__MODE") or "none").strip().lower())
' </dev/null)" || { echo "prune: could not read the pipeline's settings" >&2; return 1; }
  out="${out//$'\r'/}"
  PRUNE_TENANT="$(sed -n 1p <<<"$out")"
  PRUNE_COLLECTION="$(sed -n 2p <<<"$out")git"
  PRUNE_AUTH_MODE="$(sed -n 3p <<<"$out")"
  [[ "$PRUNE_TENANT" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "prune: unexpected tenant '$PRUNE_TENANT'" >&2; return 1; }
  [[ "$PRUNE_COLLECTION" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "prune: unexpected collection '$PRUNE_COLLECTION'" >&2; return 1; }
  case "$PRUNE_AUTH_MODE" in
    oidc | none) ;;
    *) echo "prune: unexpected auth mode '$PRUNE_AUTH_MODE'" >&2; return 1 ;;
  esac
}

# _prune_dirs: the IDs whose fixture directory exists in the ingestion
# container. Fails (instead of printing nothing) when the container can't be reached.
_prune_dirs() {
  local out
  out="$("${COMPOSE[@]}" exec -T ingestion sh -c '
    for d in /tmp/opencg-smoke-*; do
      if [ -d "$d" ]; then printf "%s\n" "${d#/tmp/opencg-smoke-}"; fi
    done
  ' </dev/null)" || return
  printf '%s\n' "${out//$'\r'/}"
}

# _prune_names IDS...: the SQL list of the chat stub's concept names for IDS.
_prune_names() {
  local id out=""
  for id in "$@"; do
    out="${out:+$out, }'Smoke catalogue $id', 'Context windows $id'"
  done
  printf '%s' "$out"
}

# _prune_uri_match IDS...: SQL matching entities under any of the IDS' prefixes.
_prune_uri_match() {
  local id out=""
  for id in "$@"; do
    out="${out:+$out OR }starts_with(source_uri, 'git://opencg-smoke-$id/')"
  done
  printf '(%s)' "$out"
}

# _prune_tombstone KIND: tombstone the IDs on stdin (one per line) through the
# pipeline API, PRUNE_CALLS_PER_BATCH per prune.py run, each run with a fresh
# token in oidc mode. Prints the number tombstoned.
_prune_tombstone() {
  local kind="$1" total=0 n=0 batch="" id count
  while IFS= read -r id || [ -n "$id" ]; do
    [ -n "$id" ] || continue
    batch="${batch}${id}"$'\n'
    n=$((n + 1))
    if [ "$n" -ge "$PRUNE_CALLS_PER_BATCH" ]; then
      count="$(_prune_tombstone_batch "$kind" "$batch")" || return 1
      total=$((total + count))
      batch="" n=0
    fi
  done
  if [ -n "$batch" ]; then
    count="$(_prune_tombstone_batch "$kind" "$batch")" || return 1
    total=$((total + count))
  fi
  printf '%s' "$total"
}

_prune_tombstone_batch() {
  local kind="$1" batch="$2" file
  local header=()
  if [ "$PRUNE_AUTH_MODE" = "oidc" ]; then
    file="$(auth_header_file opencg-smoke)" || return 1
    header=(--header-file "$file")
  fi
  printf '%s' "$batch" | python3 "$PRUNE_PY" tombstone --base "$PIPELINE_URL" --kind "$kind" \
    ${header[@]+"${header[@]}"}
}

# _prune_round IDS... (AGED IDS are in PRUNE_AGED): prune one round of copies.
_prune_round() {
  local names uri ids count
  names="$(_prune_names "$@")"
  uri="$(_prune_uri_match "$@")"

  ids="$(psql_value "
    SELECT DISTINCT e.edge_id
    FROM opencg.relationship_edge e
    JOIN opencg.concept c ON c.concept_id IN (e.from_concept_id, e.to_concept_id)
    WHERE e.tenant = '$PRUNE_TENANT' AND e.state <> 'tombstoned'
      AND c.tenant = '$PRUNE_TENANT' AND c.name IN ($names)
  ")" || return 1
  count="$(_prune_tombstone graph/edges <<<"$ids")" || return 1
  PRUNED_EDGES=$((PRUNED_EDGES + count))

  ids="$(psql_value "
    SELECT concept_id FROM opencg.concept
    WHERE tenant = '$PRUNE_TENANT' AND state <> 'tombstoned' AND name IN ($names)
  ")" || return 1
  count="$(_prune_tombstone graph/concepts <<<"$ids")" || return 1
  PRUNED_CONCEPTS=$((PRUNED_CONCEPTS + count))

  # Chunk points, live or tombstoned (parent rows never reach Qdrant).
  ids="$(psql_value "
    SELECT entity_id FROM opencg.entity
    WHERE tenant = '$PRUNE_TENANT' AND parent_entity_id IS NOT NULL AND $uri
  ")" || return 1
  if [ -n "$ids" ]; then
    count="$(python3 "$PRUNE_PY" qdrant --base "$QDRANT_URL" --collection "$PRUNE_COLLECTION" <<<"$ids")" \
      || return 1
    PRUNED_POINTS=$((PRUNED_POINTS + count))
  fi

  # An age-pruned copy's directory goes before its entities: if the prune stops
  # in between, the missing directory still selects the copy next time. A failed
  # removal stops the prune before the entities, so the copy stays selectable.
  local id
  for id in "$@"; do
    case " $PRUNE_AGED " in
      *" $id "*)
        "${COMPOSE[@]}" exec -T ingestion rm -rf "$(fixture_dir "$id")" </dev/null \
          || { echo "prune: could not remove $(fixture_dir "$id") in the ingestion container" >&2; return 1; }
        ;;
    esac
  done

  ids="$(psql_value "
    SELECT entity_id FROM opencg.entity
    WHERE tenant = '$PRUNE_TENANT' AND tombstoned_at IS NULL AND $uri
  ")" || return 1
  count="$(_prune_tombstone entities <<<"$ids")" || return 1
  PRUNED_ENTITIES=$((PRUNED_ENTITIES + count))
}

fixture_prune() {
  local keep=" $* " dirs rows id age selected=() round=()
  local id_re='^[A-Za-z0-9_-]+$' num_re='^[0-9]+$'
  for id in "$@"; do
    [[ "$id" =~ $id_re ]] || { echo "prune: bad fixture ID '$id'" >&2; return 2; }
  done
  [[ "$SMOKE_PRUNE_MAX_AGE_SECONDS" =~ $num_re ]] || {
    echo "prune: SMOKE_PRUNE_MAX_AGE_SECONDS must be a whole number of seconds (got '$SMOKE_PRUNE_MAX_AGE_SECONDS')" >&2
    return 2
  }
  _prune_settings || return 1
  dirs="$(_prune_dirs)" \
    || { echo "prune: could not list fixture directories in the ingestion container" >&2; return 1; }
  dirs=" ${dirs//$'\n'/ } "

  rows="$(psql_value "
    WITH copies AS (
      SELECT substring(source_uri FROM '^git://opencg-smoke-([A-Za-z0-9_-]+)/') AS id,
             bool_or(tombstoned_at IS NULL) AS live,
             -- Seconds since the newest change, measured by Postgres's own clock
             -- (the host's can disagree with Docker's VM after a sleep).
             GREATEST(0, extract(epoch FROM now() - max(updated_at)))::bigint AS age
      FROM opencg.entity
      WHERE tenant = '$PRUNE_TENANT' AND starts_with(source_uri, 'git://opencg-smoke-')
      GROUP BY 1
    )
    SELECT copies.id, copies.age
    FROM copies
    WHERE copies.id IS NOT NULL AND (
      copies.live
      OR EXISTS (
        SELECT 1 FROM opencg.concept c
        WHERE c.tenant = '$PRUNE_TENANT' AND c.state <> 'tombstoned'
          AND c.name IN ('Smoke catalogue ' || copies.id, 'Context windows ' || copies.id))
      OR EXISTS (
        SELECT 1 FROM opencg.relationship_edge e
        JOIN opencg.concept c ON c.concept_id IN (e.from_concept_id, e.to_concept_id)
        WHERE e.tenant = '$PRUNE_TENANT' AND e.state <> 'tombstoned' AND c.tenant = '$PRUNE_TENANT'
          AND c.name IN ('Smoke catalogue ' || copies.id, 'Context windows ' || copies.id))
    )
    ORDER BY copies.age DESC, copies.id
  ")" || { echo "prune: could not select earlier copies" >&2; return 1; }

  PRUNE_AGED=""
  while IFS='|' read -r id age; do
    [ -n "$id$age" ] || continue
    if ! [[ "$id" =~ $id_re && "$age" =~ $num_re ]]; then
      echo "prune: unexpected row from the copy query: '$id|$age'" >&2
      return 1
    fi
    case "$keep" in *" $id "*) continue ;; esac
    case "$dirs" in
      *" $id "*)
        [ "$age" -ge "$SMOKE_PRUNE_MAX_AGE_SECONDS" ] || continue
        PRUNE_AGED="$PRUNE_AGED $id"
        ;;
    esac
    selected+=("$id")
  done <<<"$rows"

  PRUNED_EDGES=0 PRUNED_CONCEPTS=0 PRUNED_POINTS=0 PRUNED_ENTITIES=0
  for id in ${selected[@]+"${selected[@]}"}; do
    round+=("$id")
    if [ "${#round[@]}" -ge "$PRUNE_COPIES_PER_ROUND" ]; then
      _prune_round "${round[@]}" || return 1
      round=()
    fi
  done
  if [ "${#round[@]}" -gt 0 ]; then
    _prune_round "${round[@]}" || return 1
  fi
  printf 'pruned %s earlier fixture copies (%s past the %ss age limit): %s entities, %s concepts, %s edges, %s Qdrant points\n' \
    "${#selected[@]}" "$(wc -w <<<"$PRUNE_AGED" | tr -d ' ')" "$SMOKE_PRUNE_MAX_AGE_SECONDS" \
    "$PRUNED_ENTITIES" "$PRUNED_CONCEPTS" "$PRUNED_EDGES" "$PRUNED_POINTS"
}

# ---------------------------------------------------------------------------
# Metrics helpers (default smoke: /metrics on every service, no Prometheus).
# ---------------------------------------------------------------------------

# metrics_missing_families: read Prometheus text from stdin, print the given
# families that have neither a `# TYPE` line nor a sample. Counters are named
# with their `_total` suffix, as they appear in the exposition.
metrics_missing_families() {
  python3 -c '
import re, sys
text = sys.stdin.read()
present = set(re.findall(r"^# TYPE (\S+) ", text, re.M))
present |= set(re.findall(r"^([A-Za-z_:][A-Za-z0-9_:]*)", text, re.M))
for family in sys.argv[1:]:
    base = family[:-6] if family.endswith("_total") else family
    names = {family, base, base + "_total", base + "_bucket", base + "_count"}
    if not names & present:
        print(family)
' "$@"
}

# metrics_sum NAME [LABEL_MATCHER...]: read Prometheus text from stdin, print
# the sum of NAME samples whose label set contains every given `key="value"`
# matcher (0 when there are none).
metrics_sum() {
  python3 -c '
import re, sys
name, matchers = sys.argv[1], sys.argv[2:]
total = 0.0
for line in sys.stdin:
    match = re.match(r"^([A-Za-z_:][A-Za-z0-9_:]*)(\{[^}]*\})?\s+(\S+)", line)
    if not match or match.group(1) != name:
        continue
    labels = match.group(2) or ""
    if all(m in labels for m in matchers):
        total += float(match.group(3))
print(f"{total:g}")
' "$@"
}

# ---------------------------------------------------------------------------
# MCP over Streamable HTTP: initialize, call one tool, close the session.
# ---------------------------------------------------------------------------

# mcp_retrieve MCP_URL QUERY: call opencg/retrieve_for_context over HTTP and
# print the result's correlation_id. In oidc mode it sends the opencg-smoke
# service account's token; in none mode OPENCG__MCP__HTTP_TOKEN when it is set
# (in the environment or .env). The token is never printed.
mcp_retrieve() {
  local token
  if [ "$TEST_AUTH_MODE" = "oidc" ]; then
    token="$(bearer_token opencg-smoke)" || { echo "no token for opencg-smoke" >&2; return 1; }
  else
    token="$(cfg OPENCG__MCP__HTTP_TOKEN "")"
  fi
  MCP_TOKEN="$token" python3 - "$1" "$2" <<'PY'
import json, os, sys, urllib.error, urllib.request

url, query = sys.argv[1], sys.argv[2]
token = os.environ.get("MCP_TOKEN", "").strip()
session = None


def post(payload, method="POST"):
    global session
    headers = {
        "content-type": "application/json",
        "accept": "application/json, text/event-stream",
        "mcp-protocol-version": "2025-03-26",
    }
    if token:
        headers["authorization"] = f"Bearer {token}"
    if session:
        headers["mcp-session-id"] = session
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            session = response.headers.get("mcp-session-id") or session
            body = response.read().decode()
            ctype = response.headers.get("content-type", "")
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"MCP {method} failed: HTTP {exc.code}") from None
    if not body.strip():
        return []
    if "text/event-stream" in ctype:
        return [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:")]
    return [json.loads(body)]


def result_for(messages, request_id):
    for message in messages:
        if message.get("id") == request_id:
            if "error" in message:
                raise SystemExit(f"MCP error: {message['error']}")
            return message["result"]
    raise SystemExit(f"no MCP response for request {request_id}")


result_for(post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-03-26",
    "capabilities": {},
    "clientInfo": {"name": "opencg-smoke", "version": "0"},
}}), 1)
post({"jsonrpc": "2.0", "method": "notifications/initialized"})
result = result_for(post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
    "name": "opencg/retrieve_for_context",
    "arguments": {"query": query, "top_k": 5, "token_budget": 1000},
}}), 2)
if result.get("isError"):
    raise SystemExit(f"tool call failed: {result['content'][0]['text']}")
payload = json.loads(result["content"][0]["text"])
try:
    post(None, method="DELETE")
except SystemExit:
    pass  # closing the session is best effort
print(payload["correlation_id"])
PY
}

# ---------------------------------------------------------------------------
# Observability overlay helpers (smoke-obs only).
# ---------------------------------------------------------------------------

# http_code URL [CURL_ARGS...]: print only the HTTP status of a GET.
http_code() {
  local url="$1"
  shift
  curl -s -o /dev/null -w '%{http_code}' "$@" "$url" || true
}

# prom_targets_down PROM_URL JOB...: print each job with no `up` target.
prom_targets_down() {
  local prom="$1"
  shift
  curl -fsS "$prom/api/v1/targets?state=active" 2>/dev/null | python3 -c '
import json, sys
try:
    targets = json.load(sys.stdin)["data"]["activeTargets"]
except Exception:
    targets = []
up = {t["labels"].get("job") for t in targets if t.get("health") == "up"}
for job in sys.argv[1:]:
    if job not in up:
        print(job)
' "$@"
}

# prom_scalar PROM_URL EXPR: print the first value of an instant query, or
# nothing when the result is empty.
prom_scalar() {
  curl -fsS -G "$1/api/v1/query" --data-urlencode "query=$2" 2>/dev/null | python3 -c '
import json, sys
try:
    result = json.load(sys.stdin)["data"]["result"]
except Exception:
    result = []
if result:
    print(result[0]["value"][1])
'
}

# tempo_trace_check TEMPO_URL CORRELATION_ID SPAN...: search Tempo for the
# correlation ID and check the trace. Prints "ok <trace_id>" when exactly one
# trace matches, every listed span name is in it, all its spans share one
# trace_id and every span carries correlation_id; otherwise prints why not.
tempo_trace_check() {
  local tempo="$1" cid="$2"
  shift 2
  local now
  now="$(date +%s)"
  curl -fsS -G "$tempo/api/search" \
    --data-urlencode "q={ span.correlation_id = \"$cid\" }" \
    --data-urlencode "start=$((now - 3600))" --data-urlencode "end=$((now + 300))" \
    2>/dev/null | TEMPO_URL="$tempo" CID="$cid" python3 -c '
import json, os, sys, urllib.request
try:
    traces = json.load(sys.stdin).get("traces") or []
except Exception:
    traces = []
if len(traces) != 1:
    print(f"search found {len(traces)} traces for the correlation_id (want 1)")
    raise SystemExit(0)
trace_id = traces[0]["traceID"]
tempo_url, cid = os.environ["TEMPO_URL"], os.environ["CID"]
url = f"{tempo_url}/api/v2/traces/{trace_id}"
with urllib.request.urlopen(url, timeout=10) as response:
    trace = json.load(response).get("trace", {})
names, trace_ids, missing_cid = set(), set(), set()
for resource in trace.get("resourceSpans", []):
    for scope in resource.get("scopeSpans", []):
        for span in scope.get("spans", []):
            names.add(span["name"])
            trace_ids.add(span["traceId"])
            attrs = {a["key"]: a.get("value", {}).get("stringValue") for a in span.get("attributes", [])}
            if attrs.get("correlation_id") != cid:
                missing_cid.add(span["name"])
wanted = set(sys.argv[1:])
if wanted - names:
    print(f"trace {trace_id} lacks spans: {sorted(wanted - names)}")
elif len(trace_ids) != 1:
    print(f"spans carry {len(trace_ids)} different trace ids")
elif missing_cid:
    print(f"spans without correlation_id={cid}: {sorted(missing_cid)}")
else:
    print(f"ok {trace_id} spans={len(names)}")
' "$@"
}
