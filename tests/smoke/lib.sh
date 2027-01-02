# shellcheck shell=bash disable=SC1091,SC2016
# (SC2016: the single-quoted `sh -c` and `python3 -c` bodies expand their own
# variables in the container or in Python, never in this shell.)
#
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
# The Keycloak env-file preflight and its Compose-compatible parser (kenv_get),
# from this checkout; the preflight itself runs against $ROOT.
KEYCLOAK_ENV_SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/scripts/keycloak-env.sh"
# shellcheck source=scripts/keycloak-env.sh
source "$KEYCLOAK_ENV_SCRIPT"

# Read a setting from the environment, else from $ROOT/.env.keycloak (the bundled
# Keycloak's secrets), else from $ROOT/.env, else a default. Both files are read
# the way Compose reads them (kenv_get), so host ports stay in step with the
# compose file's OPENCG__*__HOST_PORT values.
cfg() {
  local key="$1" default="$2" value="${!1:-}"
  if [ -z "$value" ]; then
    value="$(kenv_get_after "$ROOT/.env" "$ROOT/.env.keycloak" "$key" || true)"
  fi
  if [ -z "$value" ]; then
    value="$(kenv_get "$ROOT/.env" "$key" || true)"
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
if [ -n "${SMOKE_COMPOSE_EXTRA:-}" ]; then
  # Space-separated compose override files, applied after every other overlay
  # (used by tests/smoke/obs-negative.sh).
  read -r -a _smoke_extras <<<"$SMOKE_COMPOSE_EXTRA"
  for _smoke_extra in "${_smoke_extras[@]}"; do
    case "$_smoke_extra" in
      /*) COMPOSE+=(-f "$_smoke_extra") ;;
      *)  COMPOSE+=(-f "$ROOT/$_smoke_extra") ;;
    esac
  done
  unset _smoke_extra _smoke_extras
fi
COMPOSE+=(--env-file "$ROOT/.env" --profile dev)
# The bundled Keycloak's secrets: compose reads them only to fill in variables.
# Added only when the file exists (compose exits on a missing --env-file);
# smoke_preflight adds it after creating it.
if [ -f "$ROOT/.env.keycloak" ]; then
  COMPOSE+=(--env-file "$ROOT/.env.keycloak")
fi
if [ "$TEST_AUTH_MODE" = "oidc" ]; then
  COMPOSE+=(--profile idp)
fi

# smoke_preflight: run before anything starts or recreates services (run.sh and
# `fixture.sh up` only, never when this file is sourced). It refuses Keycloak
# secrets left in .env and, in oidc mode, creates .env.keycloak (dev/test) and
# Keycloak's database; see scripts/keycloak-env.sh. All its output is on stderr.
smoke_preflight() {
  local args=()
  if [ "$TEST_AUTH_MODE" = "oidc" ]; then
    args=(--keycloak)
  fi
  OPENCG_ROOT="$ROOT" "$KEYCLOAK_ENV_SCRIPT" ${args[@]+"${args[@]}"} || return 1
  local arg
  [ -f "$ROOT/.env.keycloak" ] || return 0
  for arg in "${COMPOSE[@]}"; do
    [ "$arg" != "$ROOT/.env.keycloak" ] || return 0
  done
  COMPOSE+=(--env-file "$ROOT/.env.keycloak")
}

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

# container_env_names SERVICE: the variable names set in SERVICE's container
# (NAME=... entries only: an unset bare compose key shows up as NAME with no '=').
# Names only; values never leave this function.
container_env_names() {
  local id
  id="$("${COMPOSE[@]}" ps -q "$1")"
  [ -n "$id" ] || { echo "no running $1 container" >&2; return 1; }
  docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$id" |
    sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' | LC_ALL=C sort -u
}

# Design D7: the bundled Keycloak's secrets reach Keycloak and (only the database
# password) Postgres, never an openCG service.
check_keycloak_secret_isolation() {
  local moved svc names hit status=0
  moved="$(kenv_names "$ROOT/.env.keycloak.example")"
  [ -n "$moved" ] || { echo "$ROOT/.env.keycloak.example assigns no variables" >&2; return 1; }
  for svc in pipeline ingestion mcp-server admin-ui; do
    names="$(container_env_names "$svc")" || return 1
    hit="$(LC_ALL=C comm -12 <(printf '%s\n' "$names") <(printf '%s\n' "$moved"))"
    if [ -n "$hit" ]; then
      echo "$svc holds Keycloak-only variables: $(printf '%s' "$hit" | tr '\n' ' ')" >&2
      status=1
    fi
    if [ "$svc" = admin-ui ]; then
      case $'\n'"$names"$'\n' in
        *$'\n'OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET$'\n'*) ;;
        *)
          echo "admin-ui lacks OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET" >&2
          status=1
          ;;
      esac
    fi
  done
  names="$(container_env_names postgres)" || return 1
  hit="$(LC_ALL=C comm -12 <(printf '%s\n' "$names") <(printf '%s\n' "$moved"))"
  if [ "$hit" != "OPENCG__KEYCLOAK__DB_PASSWORD" ]; then
    echo "postgres must hold OPENCG__KEYCLOAK__DB_PASSWORD and no other Keycloak-only variable; it holds: ${hit:-none}" >&2
    status=1
  fi
  return "$status"
}

# check_service_env: the container of every running service in the compose
# configuration holds only the variables its image sets or its compose
# `environment:` gives a value (an unset bare key gives none), and holds every one
# compose gives a value. A mismatch means a stale container. Orphans from another
# overlay are skipped; all four openCG services must be judged. A HOSTNAME the
# container holds is allowed: Docker sets it, and it is never a secret. Names
# only: compose's resolved configuration, values included, goes straight into a
# filter on stdin that prints `service<TAB>name`.
check_service_env() {
  local expected services svc id image image_names names allowed valued hit judged="" status=0
  expected="$(
    set -o pipefail
    "${COMPOSE[@]}" config --format json | python3 -c '
import json, sys
services = json.load(sys.stdin).get("services") or {}
for service, spec in services.items():
    env = spec.get("environment") or {}
    if isinstance(env, list):
        env = {item.split("=", 1)[0]: ("=" in item) or None for item in env}
    print(service, "", sep="\t")
    for key, value in env.items():
        if value is not None:
            print(service, key, sep="\t")
'
  )" || { echo "could not read the compose configuration" >&2; return 1; }
  services="$("${COMPOSE[@]}" ps --services --status running)" ||
    { echo "could not list the running services" >&2; return 1; }
  while IFS= read -r svc; do
    printf '%s\n' "$expected" | awk -F'\t' -v s="$svc" '$1 == s { f = 1 } END { exit !f }' || continue
    judged+="$svc"$'\n'
    names="$(container_env_names "$svc")" || return 1
    id="$("${COMPOSE[@]}" ps -q "$svc" | head -n 1)"
    image="$(docker inspect --format '{{.Image}}' "$id")" ||
      { echo "could not read the image of $svc's container" >&2; return 1; }
    image_names="$(
      set -o pipefail
      docker image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$image" |
        sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p'
    )" || { echo "could not read the image environment of $svc" >&2; return 1; }
    valued="$(printf '%s\n' "$expected" | awk -F'\t' -v s="$svc" '$1 == s && $2 != "" { print $2 }' | LC_ALL=C sort -u)"
    allowed="$(printf '%s\n' "$valued" "$image_names" HOSTNAME | LC_ALL=C sort -u)"
    hit="$(LC_ALL=C comm -23 <(printf '%s\n' "$names") <(printf '%s\n' "$allowed") | sed '/^$/d')"
    if [ -n "$hit" ]; then
      echo "$svc holds variables neither its compose environment nor its image sets: $(printf '%s' "$hit" | tr '\n' ' ')" >&2
      status=1
    fi
    hit="$(LC_ALL=C comm -23 <(printf '%s\n' "$valued") <(printf '%s\n' "$names") | sed '/^$/d')"
    if [ -n "$hit" ]; then
      echo "$svc lacks variables its compose environment gives it (a stale container; run make up-d): $(printf '%s' "$hit" | tr '\n' ' ')" >&2
      status=1
    fi
  done <<<"$services"
  for svc in pipeline ingestion mcp-server admin-ui; do
    case $'\n'"$judged" in
      *$'\n'"$svc"$'\n'*) ;;
      *)
        echo "$svc is not running, so its environment can't be checked" >&2
        status=1
        ;;
    esac
  done
  return "$status"
}

# ---------------------------------------------------------------------------
# Tokens (oidc mode). Client-credentials grant against the bundled Keycloak's
# host-published port; the token's `iss` is the public issuer the services
# expect. Secrets come from the environment or .env.keycloak and are never printed.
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
    opencg-smoke-prune) echo OPENCG__SMOKE_PRUNE__CLIENT_SECRET ;;
    *) return 1 ;;
  esac
}

# fetch_token CLIENT_ID: print an access token from the client-credentials grant.
fetch_token() {
  local client="$1" var secret
  var="$(client_secret_var "$client")" || { echo "unknown smoke client $client" >&2; return 2; }
  secret="$(cfg "$var" "")"
  [ -n "$secret" ] || { echo "$var is not set (environment or .env.keycloak; see .env.keycloak.example)" >&2; return 2; }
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

# ---------------------------------------------------------------------------
# Anonymous dynamic client registration (oidc mode, bundled Keycloak). Bodies
# and registration access tokens stay in AUTH_HEADER_DIR (mode 700), never on a
# command line.
# ---------------------------------------------------------------------------

# idp_registration_setting: what infra/keycloak/entrypoint.sh logged the realm
# import sets ("off", "on for local URIs, max 200 clients"), from the whole
# container log: the line is written once per container start. Empty when the
# container predates that line.
idp_registration_setting() {
  "${COMPOSE[@]}" logs --no-color keycloak 2>/dev/null |
    sed -n 's/.*keycloak-entrypoint: realm import sets anonymous client registration \(.*\) (applies on first import only.*/\1/p' |
    tail -n 1
}

# idp_registration_verdict SETTING: `pass`, `skip` or `fail` for what the dev
# smoke expects from idp_registration_setting. No line at all is a container
# that predates it: skipped locally, but a failure in CI (CI=true), which always
# starts Keycloak fresh.
idp_registration_verdict() {
  case "$1" in
    "on for local URIs"*) echo pass ;;
    "") if [ "${CI:-}" = true ]; then echo fail; else echo skip; fi ;;
    *) echo fail ;;
  esac
}

# dcr_register NAME REDIRECT_URI: anonymously register a public client on the
# OpenID Connect registration endpoint; print the HTTP status. The response
# body is kept as $AUTH_HEADER_DIR/dcr-NAME.json.
dcr_register() {
  local name="$1" uri="$2"
  [ -n "$AUTH_HEADER_DIR" ] || { echo "auth_init has not run" >&2; return 1; }
  (umask 077 && curl -sS --max-time 15 -o "$AUTH_HEADER_DIR/dcr-$name.json" -w '%{http_code}' \
    -H 'content-type: application/json' \
    -d "{\"client_name\":\"opencg-smoke-dcr-$name\",\"redirect_uris\":[\"$uri\"],\"grant_types\":[\"authorization_code\"],\"response_types\":[\"code\"],\"token_endpoint_auth_method\":\"none\"}" \
    "$OIDC_ISSUER/clients-registrations/openid-connect") || true
}

# dcr_client_id NAME: the client_id in dcr_register's response, or nothing.
dcr_client_id() {
  python3 -c '
import json, sys
try:
    print(json.load(open(sys.argv[1])).get("client_id") or "")
except Exception:
    pass
' "$AUTH_HEADER_DIR/dcr-$1.json"
}

# dcr_delete NAME: delete the client dcr_register created, with its registration
# access token; print the HTTP status.
dcr_delete() {
  local name="$1" client header="$AUTH_HEADER_DIR/dcr-$1.header"
  client="$(dcr_client_id "$name")"
  [ -n "$client" ] || { echo "no client_id in the registration response" >&2; return 1; }
  (umask 077 && python3 -c '
import json, sys
print("authorization: Bearer " + json.load(open(sys.argv[1]))["registration_access_token"])
' "$AUTH_HEADER_DIR/dcr-$name.json" >"$header") || return 1
  local code
  code="$(curl -sS --max-time 15 -o /dev/null -w '%{http_code}' -X DELETE -H "@$header" \
    "$OIDC_ISSUER/clients-registrations/openid-connect/$client" || true)"
  rm -f "$header"
  # Deleted: the response (and its token) is no longer needed by dcr_cleanup.
  [ "$code" != 204 ] || rm -f "$AUTH_HEADER_DIR/dcr-$name.json"
  printf '%s' "$code"
}

# dcr_cleanup: delete every probe client dcr_register created that is still
# registered (a probe that unexpectedly succeeded, or a run interrupted before
# its delete), each with its own registration access token. The exit trap
# runs it before auth_cleanup, which removes the responses holding those
# tokens. Best effort and quiet.
dcr_cleanup() {
  local file name
  [ -n "$AUTH_HEADER_DIR" ] && [ -d "$AUTH_HEADER_DIR" ] || return 0
  for file in "$AUTH_HEADER_DIR"/dcr-*.json; do
    [ -f "$file" ] || continue
    name="${file##*/dcr-}"
    name="${name%.json}"
    if [ -n "$(dcr_client_id "$name")" ]; then
      dcr_delete "$name" >/dev/null 2>&1 || true
    fi
    rm -f "$file"
  done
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
# and digits (so the text search can't split it on hyphens), + the first 10
# hex digits of the raw ID's SHA-256 (so IDs that fold alike, such as `AB`,
# `a-b` and `a_b`, still get different tokens). Match it as a whole word.
fixture_token() {
  local folded hash
  folded="$(printf '%s' "$1" | LC_ALL=C tr '[:upper:]' '[:lower:]' | LC_ALL=C tr -cd 'a-z0-9')"
  hash="$(python3 -c 'import hashlib, sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest()[:10])' "$1")" \
    || return
  printf 'smk%s%s' "$folded" "$hash"
}

# fixture_create RUN_ID [stub|cloud]: copy the committed fixture, stamp the run
# ID (the chat stub derives run-unique concept names from it) and the run token
# (every chunk carries it) into it, and commit.
# The fixture files fixture_create stamps: every file in the committed fixture
# (services/ingestion/tests/test_smoke_fixture_chunks.py reads this line and
# checks it against the fixture directory).
SMOKE_FIXTURE_STAMPED="README.md context_tools.py"

# The fixture registry: every commit fixture_create and fixture_add_phrase make,
# by fixture ID, in a schema of its own in the stack's Postgres (so every run,
# suite and checkout on the stack shares it, and recreating a container keeps
# it). The prune touches only entities ingested from a registered commit, so a
# real repository that happens to be named opencg-smoke-<something> is never
# pruned (isolate-smoke-fixtures, design D7).
FIXTURE_REGISTRY=opencg_smoke.fixture_copy
FIXTURE_REGISTRY_DDL="
    SET client_min_messages = warning;
    CREATE SCHEMA IF NOT EXISTS opencg_smoke;
    CREATE TABLE IF NOT EXISTS $FIXTURE_REGISTRY (
      fixture_id  TEXT NOT NULL,
      revision    TEXT NOT NULL,
      recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (fixture_id, revision)
    );"

# fixture_register ID REVISION: record a fixture commit.
fixture_register() {
  local id="$1" revision="${2//$'\r'/}"
  [[ "$id" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "bad fixture ID '$id'" >&2; return 2; }
  [[ "$revision" =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]] \
    || { echo "fixture $id: '$revision' is not a Git commit ID" >&2; return 1; }
  psql_value "$FIXTURE_REGISTRY_DDL
    INSERT INTO $FIXTURE_REGISTRY (fixture_id, revision) VALUES ('$id', '$revision')
    ON CONFLICT DO NOTHING;
  " >/dev/null || { echo "fixture $id: could not record commit $revision in $FIXTURE_REGISTRY" >&2; return 1; }
}

fixture_create() {
  local run_id="$1" mode="${2:-stub}" revision
  revision="$("${COMPOSE[@]}" exec -T ingestion sh -c '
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
    git -C "$destination" rev-parse HEAD
  ' sh "$(fixture_dir "$run_id")" "$run_id" "$mode" "$(fixture_token "$run_id")" "$SMOKE_FIXTURE_STAMPED")" \
    || return
  # Recorded before anything is ingested from it: a copy is either registered
  # or never ingested.
  fixture_register "$run_id" "$(tail -n 1 <<<"$revision")"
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
      -e OPENCG__PROVIDERS__CHAT__ADAPTER=ollama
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

# fixture_induce RUN_ID [stub|cloud]: propose concept kinds from the copy's
# concepts (`induce-kinds`), which the chat stub answers with canned kinds whose
# names carry the run ID. The e2e overlay lowers the induction threshold.
fixture_induce() {
  local run_id="$1" mode="${2:-stub}"
  local args=(exec -T)
  if [ "$mode" = "stub" ]; then
    args+=(
      -e OPENCG__PROVIDERS__CHAT__ADAPTER=ollama
      -e OPENCG__PROVIDERS__CHAT__BASE_URL=http://smoke-chat:11434
      -e OPENCG__PROVIDERS__CHAT__PROVIDER=ollama
      -e OPENCG__PROVIDERS__CHAT__MODEL=smoke-chat
      -e OPENCG__PROVIDERS__CHAT__API_KEY=
    )
  fi
  "${COMPOSE[@]}" "${args[@]}" ingestion \
    uv run --package opencg-ingestion \
    python -m opencg_ingestion.cli induce-kinds --source "$(fixture_prefix "$run_id")"
}

# fixture_new RUN_ID, fixture_put RUN_ID NAME CONTENT, fixture_commit RUN_ID:
# build a small fixture repository file by file (the document-link fixtures).
fixture_new() {
  "${COMPOSE[@]}" exec -T ingestion sh -c 'rm -rf "$1" && mkdir -p "$1"' sh "$(fixture_dir "$1")"
}
fixture_put() {
  "${COMPOSE[@]}" exec -T ingestion sh -c 'printf "%s\n" "$3" >"$1/$2"' sh "$(fixture_dir "$1")" "$2" "$3"
}
fixture_commit() {
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    git -C "$1" init -q
    git -C "$1" config user.name "openCG Smoke"
    git -C "$1" config user.email "smoke@localhost"
    git -C "$1" add .
    git -C "$1" commit -qm "smoke fixture"
  ' sh "$(fixture_dir "$1")"
}

# fixture_add_phrase RUN_ID: append a privileged-legal line carrying the copy's
# run token to the fixture's README and commit, for the confidential:legal copy.
fixture_add_phrase() {
  local revision
  revision="$("${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    printf "\nPrivileged legal matter %s: settlement terms are restricted.\n" "$2" >>"$1/README.md"
    git -C "$1" add README.md
    git -C "$1" commit -qm "legal phrase"
    git -C "$1" rev-parse HEAD
  ' sh "$(fixture_dir "$1")" "$(fixture_token "$1")")" || return
  fixture_register "$1" "$(tail -n 1 <<<"$revision")"
}

# fixture_add_versions RUN_ID PHRASE: add a superseded and a current version of one
# document, declared in front matter, with PHRASE so retrieval can single them out.
fixture_add_versions() {
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    printf "%s\n" "---" "id: smoke-fee-schedule-v1" "version: 1" \
      "superseded_by: smoke-fee-schedule" "---" "# Smoke fee schedule (superseded)" "" \
      "The $2 returned-item fee was 13 dollars." >"$1/fee-schedule-v1.md"
    printf "%s\n" "---" "id: smoke-fee-schedule" "version: 2" \
      "supersedes: [smoke-fee-schedule-v1]" "---" "# Smoke fee schedule" "" \
      "The $2 returned-item fee is 15 dollars." >"$1/fee-schedule.md"
    git -C "$1" add fee-schedule-v1.md fee-schedule.md
    git -C "$1" commit -qm "two versions"
  ' sh "$(fixture_dir "$1")" "$2"
}

# fixture_remove RUN_ID: delete the fixture copy (catalogue rows stay; every
# assertion is scoped to the run's source_uri prefix). Best effort, for traps;
# the prune removes directories itself and fails if it can't.
fixture_remove() {
  "${COMPOSE[@]}" exec -T ingestion rm -rf "$(fixture_dir "$1")" >/dev/null 2>&1 || true
}

# ---------------------------------------------------------------------------
# Prune earlier fixture copies (isolate-smoke-fixtures, design D2-D4, D7).
#
# fixture_prune [KEEP_ID...]: tombstone, through the pipeline API, what earlier
# fixture copies left behind, and delete their Qdrant points. It touches only
# what a copy provably owns (_prune_owned_sql): entities ingested from one of
# its registered commits, the chat stub's two concepts named after it, first
# seen in those entities and linked to no evidence from elsewhere, and edges at
# those concepts with evidence from those entities only. A copy is pruned when
# it still has work (an owned live entity, concept or edge) and it is finished:
# its directory is gone from the ingestion container, or its newest owned
# entity is older than SMOKE_PRUNE_MAX_AGE_SECONDS. Copies are pruned in rounds,
# and each round selects its copies again first. Per round, in order: Qdrant
# points, edges, concepts, the directories of age-pruned copies, entities. Each
# step leaves a copy selectable until the last is done, so a stopped prune
# selects it again. Ownership is checked again where each change is made: every
# batch of tombstones is selected right before it is sent, an entity tombstone
# fails if the row was written after that, and a Qdrant point is deleted only
# while its payload still holds the owned chunk's text. Safe to rerun.
#
# fixture_adopt [--yes]: register copies made before the registry existed (see
# below), so the prune can remove them.
# ---------------------------------------------------------------------------

SMOKE_PRUNE_MAX_AGE_SECONDS="${SMOKE_PRUNE_MAX_AGE_SECONDS:-7200}"
PRUNE_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/prune.py"
PRUNE_COPIES_PER_ROUND=25 # copies pruned together, step by step
PRUNE_CALLS_PER_BATCH=200 # API calls per prune.py run (one fresh token each)
# Marks this run's prune.py in the pipeline container, for kill_prune_helpers.
# Unique per sourcing shell (its subshells share it), so stopping one prune
# never stops another's helper.
PRUNE_HELPER_TAG="opencg-smoke-prune-$$-${RANDOM}${RANDOM}"
PRUNE_TENANT=""
PRUNE_COLLECTION=""
PRUNE_QDRANT_URL=""
PRUNE_AUTH_MODE=""
PRUNE_CLIENT=opencg-smoke

# _prune_settings: tenant, Qdrant URL and collection prefix from the running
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
print(cfg.qdrant.url)
print((os.environ.get("OPENCG__AUTH__MODE") or "none").strip().lower())
' </dev/null)" || { echo "prune: could not read the pipeline's settings" >&2; return 1; }
  out="${out//$'\r'/}"
  PRUNE_TENANT="$(sed -n 1p <<<"$out")"
  PRUNE_COLLECTION="$(sed -n 2p <<<"$out")git"
  PRUNE_QDRANT_URL="$(sed -n 3p <<<"$out")"
  PRUNE_AUTH_MODE="$(sed -n 4p <<<"$out")"
  [[ "$PRUNE_TENANT" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "prune: unexpected tenant '$PRUNE_TENANT'" >&2; return 1; }
  [[ "$PRUNE_COLLECTION" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "prune: unexpected collection '$PRUNE_COLLECTION'" >&2; return 1; }
  # Not printed: a URL can carry credentials. Like qdrant-client, accept
  # `host:port` with no scheme (prune.py reads it as http, port 6333 if none).
  if [[ ! "$PRUNE_QDRANT_URL" =~ ^[^[:space:]]+$ ]] \
    || [[ "$PRUNE_QDRANT_URL" == *://* && ! "$PRUNE_QDRANT_URL" =~ ^https?://[^/] ]] \
    || [[ "$PRUNE_QDRANT_URL" == /* ]]; then
    echo "prune: the pipeline's Qdrant URL is not an http(s) URL" >&2
    return 1
  fi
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

# _prune_owned_sql [IDS...]: the CTEs every prune query starts with, for the
# configured tenant (and, given IDS, only those copies). What a copy owns:
#   owned          its entities, live or tombstoned, under its prefix AND at
#                  one of its registered commits;
#   named          the chat stub's concepts named after it AND first seen in
#                  one of its owned entities;
#   stub_edges     edges at one of those concepts with evidence, all of it from
#                  its owned entities;
#   stub_concepts  the named concepts no edge links to evidence from anywhere
#                  else (edges and evidence counted whatever their state: a
#                  tombstoned edge or entity is still another source's).
# IDS must already match [A-Za-z0-9_-]+.
_prune_owned_sql() {
  local id only=""
  for id in "$@"; do
    only="${only:+$only, }'$id'"
  done
  printf '%s' "
    owned AS (
      SELECT r.fixture_id AS id, e.entity_id, e.parent_entity_id, e.tombstoned_at, e.updated_at, e.body
      FROM opencg.entity e
      JOIN $FIXTURE_REGISTRY r
        ON r.fixture_id = substring(e.source_uri FROM '^git://opencg-smoke-([A-Za-z0-9_-]+)/')
        AND r.revision = e.source_revision
      WHERE e.tenant = '$PRUNE_TENANT' AND starts_with(e.source_uri, 'git://opencg-smoke-')
        ${only:+AND r.fixture_id IN ($only)}
    ),
    named AS (
      SELECT DISTINCT o.id, c.concept_id, c.state
      FROM owned o
      JOIN opencg.concept c ON c.source_entity_id = o.entity_id
      WHERE c.tenant = '$PRUNE_TENANT'
        AND c.name IN ('Smoke catalogue ' || o.id, 'Context windows ' || o.id)
    ),
    stub_edges AS (
      SELECT DISTINCT k.id, e.edge_id, e.state
      FROM named k
      JOIN opencg.relationship_edge e ON k.concept_id IN (e.from_concept_id, e.to_concept_id)
      WHERE e.tenant = '$PRUNE_TENANT'
        AND EXISTS (SELECT 1 FROM opencg.relationship_evidence v WHERE v.edge_id = e.edge_id)
        AND NOT EXISTS (
          SELECT 1 FROM opencg.relationship_evidence v
          WHERE v.edge_id = e.edge_id
            AND NOT EXISTS (SELECT 1 FROM owned o WHERE o.id = k.id AND o.entity_id = v.entity_id))
    ),
    stub_concepts AS (
      SELECT k.id, k.concept_id, k.state
      FROM named k
      WHERE NOT EXISTS (
        SELECT 1 FROM opencg.relationship_edge e
        JOIN opencg.relationship_evidence v ON v.edge_id = e.edge_id
        WHERE e.tenant = '$PRUNE_TENANT' AND k.concept_id IN (e.from_concept_id, e.to_concept_id)
          AND NOT EXISTS (SELECT 1 FROM owned o WHERE o.id = k.id AND o.entity_id = v.entity_id))
    )"
}

# _prune_qdrant: delete the points of the chunks on stdin (JSON lines of id and
# text), with prune.py run inside the pipeline container, so it reaches the
# Qdrant the pipeline itself uses (its URL, its network). Prints the number deleted.
_prune_qdrant() {
  "${COMPOSE[@]}" exec -T pipeline python3 -c "$(cat "$PRUNE_PY")" qdrant \
    --tag "$PRUNE_HELPER_TAG" --base "$PRUNE_QDRANT_URL" --collection "$PRUNE_COLLECTION" \
    --tenant "$PRUNE_TENANT"
}

# kill_prune_helpers: stop this run's prune.py if it is still running in the
# pipeline container. `docker compose exec` passes no signal on, so stopping a
# prune on the host leaves its in-container helper running. Best effort, and
# given at most 5 s, so stopping a prune never hangs on an unreachable stack.
kill_prune_helpers() {
  local pid tries=0
  "${COMPOSE[@]}" exec -T pipeline sh -c '
    for proc in /proc/[0-9]*; do
      [ "${proc##*/}" = "$$" ] && continue
      cmd=$(tr "\0" " " < "$proc/cmdline" 2>/dev/null || true)
      case "$cmd" in
        *" --tag $1 "*) kill "${proc##*/}" 2>/dev/null || true ;;
      esac
    done
  ' sh "$PRUNE_HELPER_TAG" </dev/null >/dev/null 2>&1 &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$tries" -ge 50 ]; then
      kill "$pid" 2>/dev/null || true
      break
    fi
    sleep 0.1
    tries=$((tries + 1))
  done
  wait "$pid" 2>/dev/null || true
}

# _prune_tombstone KIND SQL [--expect-updated-at]: tombstone through the
# pipeline API what SQL selects (one ID per line, at most PRUNE_CALLS_PER_BATCH
# rows; with --expect-updated-at, `<id>|<updated_at µs>`), and run SQL again
# until it selects nothing. So each batch is checked against the ownership
# rules right before it is sent, and each prune.py run gets a fresh token in
# oidc mode. Prints the number tombstoned.
_prune_tombstone() {
  local kind="$1" sql="$2" expect="${3:-}" total=0 rows previous="" count
  while :; do
    rows="$(psql_value "$sql")" || return 1
    [ -n "$rows" ] || break
    if [ "$rows" = "$previous" ]; then
      echo "prune: $kind selected again right after they were tombstoned" >&2
      return 1
    fi
    count="$(_prune_tombstone_batch "$kind" "$rows" ${expect:+"$expect"})" || return 1
    total=$((total + count))
    previous="$rows"
  done
  printf '%s' "$total"
}

_prune_tombstone_batch() {
  local kind="$1" batch="$2" file hidden="" count direct=0
  shift 2
  local header=() extra=()
  if [ "$PRUNE_AUTH_MODE" = "oidc" ]; then
    file="$(auth_header_file "$PRUNE_CLIENT")" || return 1
    header=(--header-file "$file")
  fi
  # A graph item the prune's identity may not see answers 404 (graph
  # entitlement); those IDs are tombstoned directly (fix-legal-fixture-prune D4).
  case "$kind" in
    graph/*)
      hidden="$(mktemp "${TMPDIR:-/tmp}/opencg-prune-hidden.XXXXXX")" || return 1
      extra=(--not-found-file "$hidden")
      ;;
  esac
  count="$(printf '%s\n' "$batch" | python3 "$PRUNE_PY" tombstone --base "$PIPELINE_URL" \
    --kind "$kind" ${header[@]+"${header[@]}"} ${extra[@]+"${extra[@]}"} "$@")" \
    || { [ -z "$hidden" ] || rm -f "$hidden"; return 1; }
  if [ -n "$hidden" ]; then
    if [ -s "$hidden" ]; then
      direct="$(_prune_graph_direct "$kind" <"$hidden")" || { rm -f "$hidden"; return 1; }
    fi
    rm -f "$hidden"
  fi
  printf '%s' "$((count + direct))"
}

# _prune_graph_direct KIND: tombstone the graph IDs on stdin through the
# pipeline's GraphStore, in its container (prune.py graph-direct).
_prune_graph_direct() {
  "${COMPOSE[@]}" exec -T pipeline uv run --no-sync --package opencg-pipeline \
    python -c "$(cat "$PRUNE_PY")" graph-direct --tag "$PRUNE_HELPER_TAG" --kind "$1" \
    --tenant "$PRUNE_TENANT" --actor "opencg-smoke-prune (direct)"
}

# _prune_select [IDS...]: which copies (all, or only IDS) to prune now, oldest
# first, into PRUNE_SELECTED; the age-pruned ones, whose directories go too,
# into PRUNE_AGED. Leaves out the IDs in PRUNE_KEEP.
PRUNE_KEEP=" "
PRUNE_SELECTED=()
PRUNE_AGED=""
_prune_select() {
  local rows dirs id age id_re='^[A-Za-z0-9_-]+$' num_re='^[0-9]+$'
  PRUNE_SELECTED=()
  PRUNE_AGED=""
  rows="$(psql_value "-- prune: select
    WITH $(_prune_owned_sql "$@"),
    copies AS (
      SELECT id,
             bool_or(tombstoned_at IS NULL) AS live,
             -- Seconds since the newest change, measured by Postgres's own clock
             -- (the host's can disagree with Docker's VM after a sleep).
             GREATEST(0, extract(epoch FROM now() - max(updated_at)))::bigint AS age
      FROM owned
      GROUP BY id
    )
    SELECT c.id, c.age
    FROM copies c
    WHERE c.live
      OR EXISTS (SELECT 1 FROM stub_concepts k WHERE k.id = c.id AND k.state <> 'tombstoned')
      OR EXISTS (SELECT 1 FROM stub_edges s WHERE s.id = c.id AND s.state <> 'tombstoned')
    ORDER BY c.age DESC, c.id
  ")" || { echo "prune: could not select earlier copies" >&2; return 1; }

  # Listed after the query: a run makes its directory before its first entity,
  # so a copy the query saw either still has its directory here or has finished.
  dirs="$(_prune_dirs)" \
    || { echo "prune: could not list fixture directories in the ingestion container" >&2; return 1; }
  dirs=" ${dirs//$'\n'/ } "

  while IFS='|' read -r id age; do
    [ -n "$id$age" ] || continue
    if ! [[ "$id" =~ $id_re && "$age" =~ $num_re ]]; then
      echo "prune: unexpected row from the copy query: '$id|$age'" >&2
      return 1
    fi
    case "$PRUNE_KEEP" in *" $id "*) continue ;; esac
    case "$dirs" in
      *" $id "*)
        [ "$age" -ge "$SMOKE_PRUNE_MAX_AGE_SECONDS" ] || continue
        PRUNE_AGED="$PRUNE_AGED $id"
        ;;
    esac
    PRUNE_SELECTED+=("$id")
  done <<<"$rows"
}

# _prune_round IDS...: select IDS again (a run may have started since the
# copies were first selected), then prune what is still selected.
_prune_round() {
  local owned ids count id
  _prune_select "$@" || return 1
  [ "${#PRUNE_SELECTED[@]}" -gt 0 ] || return 0
  set -- "${PRUNE_SELECTED[@]}"
  PRUNED_COPIES=$((PRUNED_COPIES + $#))
  PRUNED_AGED=$((PRUNED_AGED + $(wc -w <<<"$PRUNE_AGED")))
  owned="$(_prune_owned_sql "$@")"

  # Points first: until the copy's graph objects and entities are tombstoned it
  # stays selectable, so a failed delete is retried by the next prune. Chunk
  # points only, live or tombstoned (parent rows never reach Qdrant), each with
  # its text, which the delete matches against the point's payload.
  ids="$(psql_value "-- prune: chunks
    WITH $owned
    SELECT json_build_object('id', entity_id::text, 'text', body)
    FROM owned WHERE parent_entity_id IS NOT NULL
  ")" || return 1
  if [ -n "$ids" ]; then
    count="$(_prune_qdrant <<<"$ids")" || return 1
    PRUNED_POINTS=$((PRUNED_POINTS + count))
  fi

  count="$(_prune_tombstone graph/edges "-- prune: edges
    WITH $owned
    SELECT DISTINCT edge_id FROM stub_edges WHERE state <> 'tombstoned'
    ORDER BY edge_id LIMIT $PRUNE_CALLS_PER_BATCH
  ")" || return 1
  PRUNED_EDGES=$((PRUNED_EDGES + count))

  count="$(_prune_tombstone graph/concepts "-- prune: concepts
    WITH $owned
    SELECT DISTINCT concept_id FROM stub_concepts WHERE state <> 'tombstoned'
    ORDER BY concept_id LIMIT $PRUNE_CALLS_PER_BATCH
  ")" || return 1
  PRUNED_CONCEPTS=$((PRUNED_CONCEPTS + count))

  # An age-pruned copy's directory goes before its entities: if the prune stops
  # in between, the missing directory still selects the copy next time. A failed
  # removal stops the prune before the entities, so the copy stays selectable.
  for id in "$@"; do
    case " $PRUNE_AGED " in
      *" $id "*)
        "${COMPOSE[@]}" exec -T ingestion rm -rf "$(fixture_dir "$id")" </dev/null \
          || { echo "prune: could not remove $(fixture_dir "$id") in the ingestion container" >&2; return 1; }
        ;;
    esac
  done

  # Each with the updated_at it has now: the tombstone returns the row's
  # updated_at from the same UPDATE, so prune.py stops on a row written since.
  count="$(_prune_tombstone entities "-- prune: entities
    WITH $owned
    SELECT entity_id, (extract(epoch FROM updated_at) * 1000000)::bigint
    FROM owned WHERE tombstoned_at IS NULL
    ORDER BY entity_id LIMIT $PRUNE_CALLS_PER_BATCH
  " --expect-updated-at)" || return 1
  PRUNED_ENTITIES=$((PRUNED_ENTITIES + count))
}

fixture_prune() {
  local id registry candidates=() round=()
  local id_re='^[A-Za-z0-9_-]+$' num_re='^[0-9]+$'
  for id in "$@"; do
    [[ "$id" =~ $id_re ]] || { echo "prune: bad fixture ID '$id'" >&2; return 2; }
  done
  [[ "$SMOKE_PRUNE_MAX_AGE_SECONDS" =~ $num_re ]] || {
    echo "prune: SMOKE_PRUNE_MAX_AGE_SECONDS must be a whole number of seconds (got '$SMOKE_PRUNE_MAX_AGE_SECONDS')" >&2
    return 2
  }
  PRUNE_KEEP=" $* "
  _prune_settings || return 1
  # Decided here, in the caller's shell, so every batch's subshell sees it.
  PRUNE_CLIENT=opencg-smoke
  if [ "$PRUNE_AUTH_MODE" = "oidc" ]; then
    if auth_header_file opencg-smoke-prune >/dev/null 2>&1; then
      PRUNE_CLIENT=opencg-smoke-prune
    else
      echo "prune: no token for opencg-smoke-prune; using opencg-smoke (graph items it may not see are tombstoned directly)" >&2
    fi
  fi

  registry="$(psql_value "-- prune: registry
    SELECT to_regclass('$FIXTURE_REGISTRY') IS NOT NULL
  ")" || { echo "prune: could not look up $FIXTURE_REGISTRY" >&2; return 1; }
  if [ "$registry" != t ]; then
    echo "pruned 0 earlier fixture copies: no fixture has been registered on this stack yet"
    return 0
  fi

  _prune_select || return 1
  candidates=(${PRUNE_SELECTED[@]+"${PRUNE_SELECTED[@]}"})

  PRUNED_COPIES=0 PRUNED_AGED=0
  PRUNED_EDGES=0 PRUNED_CONCEPTS=0 PRUNED_POINTS=0 PRUNED_ENTITIES=0
  for id in ${candidates[@]+"${candidates[@]}"}; do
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
    "$PRUNED_COPIES" "$PRUNED_AGED" "$SMOKE_PRUNE_MAX_AGE_SECONDS" \
    "$PRUNED_ENTITIES" "$PRUNED_CONCEPTS" "$PRUNED_EDGES" "$PRUNED_POINTS"
}

# ---------------------------------------------------------------------------
# Copies made before the registry. Fixture commits are registered only since
# the registry exists, so the prune never touches copies older stacks left.
# fixture_adopt [--yes] offers, once, the commits whose entities look exactly
# like a fixture copy, in the configured tenant:
#   - every entity at the commit is README.md or context_tools.py (or one of
#     their chunks) under git://opencg-smoke-<id>/;
#   - its README at that commit is stamped `Smoke run: <id>` on a line of its
#     own (optionally followed by ` (token smk…)`) and has the fixture's
#     `The amber-context protocol` paragraph.
# It lists them and registers them only after a `y` at the terminal, or with
# --yes; the insert checks the same rules again. The prune's own ownership
# rules still apply after that.
# ---------------------------------------------------------------------------

_adoptable_sql() {
  printf '%s' "
    copies AS (
      SELECT substring(e.source_uri FROM '^git://opencg-smoke-([A-Za-z0-9_-]+)/') AS id,
             e.source_revision AS revision, e.source_uri, e.parent_entity_id, e.body, e.updated_at
      FROM opencg.entity e
      WHERE e.tenant = '$PRUNE_TENANT' AND starts_with(e.source_uri, 'git://opencg-smoke-')
    ),
    adoptable AS (
      SELECT c.id, c.revision, count(*) AS entities,
             GREATEST(0, extract(epoch FROM now() - max(c.updated_at)))::bigint AS age
      FROM copies c
      WHERE c.id IS NOT NULL AND c.revision ~ '^[0-9a-f]{40}([0-9a-f]{24})?\$'
      GROUP BY c.id, c.revision
      HAVING bool_and(split_part(c.source_uri, '#', 1) IN (
               'git://opencg-smoke-' || c.id || '/README.md',
               'git://opencg-smoke-' || c.id || '/context_tools.py'))
        AND bool_or(c.parent_entity_id IS NULL
               AND c.source_uri = 'git://opencg-smoke-' || c.id || '/README.md'
               AND c.body ~ ('(^|\n)Smoke run: ' || c.id || '( \(token smk[a-z0-9]+\))?(\n|\$)')
               AND strpos(c.body, 'The amber-context protocol') > 0)
        AND NOT EXISTS (
          SELECT 1 FROM $FIXTURE_REGISTRY r WHERE r.fixture_id = c.id AND r.revision = c.revision)
    )"
}

# _human_age SECONDS: 3d, 5h, 12m or 40s.
_human_age() {
  if [ "$1" -ge 86400 ]; then printf '%sd' $(($1 / 86400))
  elif [ "$1" -ge 3600 ]; then printf '%sh' $(($1 / 3600))
  elif [ "$1" -ge 60 ]; then printf '%sm' $(($1 / 60))
  else printf '%ss' "$1"
  fi
}

fixture_adopt() {
  local yes=0 rows id revision entities age pairs="" n=0 answer count
  local id_re='^[A-Za-z0-9_-]+$' rev_re='^[0-9a-f]{40}([0-9a-f]{24})?$' num_re='^[0-9]+$'
  case "$*" in
    "") ;;
    --yes) yes=1 ;;
    *) echo "adopt: the only option is --yes (got '$*')" >&2; return 2 ;;
  esac
  _prune_settings || return 1
  psql_value "-- prune: ddl
    $FIXTURE_REGISTRY_DDL" >/dev/null \
    || { echo "adopt: could not create $FIXTURE_REGISTRY" >&2; return 1; }
  rows="$(psql_value "-- prune: adoptable
    WITH $(_adoptable_sql)
    SELECT id, revision, entities, age FROM adoptable ORDER BY age DESC, id, revision
  ")" || { echo "adopt: could not look for fixture copies" >&2; return 1; }

  while IFS='|' read -r id revision entities age; do
    [ -n "$id$revision" ] || continue
    if ! [[ "$id" =~ $id_re && "$revision" =~ $rev_re && "$entities" =~ $num_re && "$age" =~ $num_re ]]; then
      echo "adopt: unexpected row from the copy query: '$id|$revision|$entities|$age'" >&2
      return 1
    fi
    [ "$n" -gt 0 ] || echo "Fixture copies in tenant $PRUNE_TENANT made before the registry:"
    printf '  %s  commit %s  %s entities, last changed %s ago\n' \
      "$id" "${revision:0:12}" "$entities" "$(_human_age "$age")"
    pairs="${pairs:+$pairs, }('$id', '$revision')"
    n=$((n + 1))
  done <<<"$rows"
  if [ "$n" -eq 0 ]; then
    echo "adopted 0 fixture copies: none was made before the registry"
    return 0
  fi

  if [ "$yes" != 1 ]; then
    if [ ! -t 0 ]; then
      echo "adopt: nothing registered; answer at a terminal, or run again with --yes" >&2
      return 1
    fi
    printf 'Register these %s copies, so that the prune can remove them? [y/N] ' "$n"
    read -r answer || answer=""
    case "$answer" in
      y | Y | yes | Yes | YES) ;;
      *)
        echo "adopted 0 fixture copies: not confirmed"
        return 0
        ;;
    esac
  fi

  count="$(psql_value "-- prune: adopt
    WITH $(_adoptable_sql),
    added AS (
      INSERT INTO $FIXTURE_REGISTRY (fixture_id, revision)
      SELECT id, revision FROM adoptable WHERE (id, revision) IN ($pairs)
      ON CONFLICT DO NOTHING
      RETURNING 1
    )
    SELECT count(*) FROM added
  ")" || { echo "adopt: could not register the copies" >&2; return 1; }
  echo "adopted $count fixture copies; run tests/smoke/fixture.sh prune to prune them"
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

# mcp_tool_call MCP_URL TOOL ARGS_JSON: call one tool over HTTP and print the
# text of its result. In oidc mode it sends the opencg-smoke service account's
# token; in none mode OPENCG__MCP__HTTP_TOKEN when it is set (in the environment
# or .env). The token is never printed.
mcp_tool_call() {
  local token
  if [ "$TEST_AUTH_MODE" = "oidc" ]; then
    token="$(bearer_token opencg-smoke)" || { echo "no token for opencg-smoke" >&2; return 1; }
  else
    token="$(cfg OPENCG__MCP__HTTP_TOKEN "")"
  fi
  MCP_TOKEN="$token" python3 - "$1" "$2" "$3" <<'PY'
import json, os, sys, urllib.error, urllib.request

url, tool, arguments = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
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
    "name": tool,
    "arguments": arguments,
}}), 2)
if result.get("isError"):
    raise SystemExit(f"tool call failed: {result['content'][0]['text']}")
try:
    post(None, method="DELETE")
except SystemExit:
    pass  # closing the session is best effort
print(result["content"][0]["text"])
PY
}

# mcp_retrieve MCP_URL QUERY: call opencg/retrieve_for_context as opencg-smoke
# and print the result's correlation ID.
mcp_retrieve() {
  local text
  text="$(mcp_tool_call "$1" opencg/retrieve_for_context \
    "$(python3 -c 'import json, sys; print(json.dumps({"query": sys.argv[1], "top_k": 5, "token_budget": 1000}))' "$2")")" \
    || return 1
  printf '%s' "$text" | python3 -c 'import json, sys; print(json.load(sys.stdin)["correlation_id"])'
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

# ----- Loki (observability overlay) ------------------------------------------
#
# Loki's OTLP path keeps `service_name` as a stream label and `trace_id`,
# `span_id` and the record attributes (`correlation_id`, ...) as structured
# metadata. Every helper asks for categorised labels and merges the stream
# labels with each entry's metadata, so it reads the same either way.

# loki_entries LOKI_URL QUERY START_NS LIMIT: print a JSON list of
# {"line", "labels"} objects (labels = stream labels + metadata), or nothing
# when the query fails.
loki_entries() {
  local loki="$1" query="$2" start="$3" limit="$4"
  curl -fsS -G "$loki/loki/api/v1/query_range" \
    -H 'X-Loki-Response-Encoding-Flags: categorize-labels' \
    --data-urlencode "query=$query" \
    --data-urlencode "start=$start" \
    --data-urlencode "end=$(( $(date +%s) + 300 ))000000000" \
    --data-urlencode "limit=$limit" \
    --data-urlencode "direction=forward" \
    2>/dev/null | python3 -c '
import json, sys
try:
    result = json.load(sys.stdin)["data"]["result"]
except Exception:
    raise SystemExit(0)
entries = []
for stream in result:
    base = dict(stream.get("stream") or {})
    for value in stream.get("values") or []:
        labels = dict(base)
        if len(value) > 2 and isinstance(value[2], dict):
            # Categorised ({"structuredMetadata": {...}, "parsed": {...}}) or flat.
            for key, group in value[2].items():
                if isinstance(group, dict):
                    labels.update(group)
                else:
                    labels[key] = group
        entries.append({"line": value[1], "labels": labels})
print(json.dumps(entries))
'
}

# loki_call_check LOKI_URL CORRELATION_ID TRACE_ID START_NS: prints "ok <n>"
# when the call's lines come from both the MCP server and the pipeline and all
# carry TRACE_ID (compared as 32 lower-case hex digits); otherwise why not.
loki_call_check() {
  local loki="$1" cid="$2" trace_id="$3" start="$4"
  loki_entries "$loki" "{service_name=~\"opencg-.+\"} | correlation_id=\"$cid\"" "$start" 1000 \
    | python3 -c '
import json, sys
raw = sys.stdin.read().strip()
if not raw:
    print("Loki query failed")
    raise SystemExit(0)
entries = json.loads(raw)
norm = lambda t: (t or "").lower().zfill(32)
want = norm(sys.argv[1])
services = {e["labels"].get("service_name") for e in entries}
missing = {"opencg-mcp-server", "opencg-pipeline"} - services
traces = {norm(e["labels"].get("trace_id")) for e in entries}
if missing:
    print(f"no lines from {sorted(missing)} (found {sorted(s for s in services if s)})")
elif traces != {want}:
    print(f"lines carry trace ids {sorted(traces)}, want {want}")
else:
    print(f"ok {len(entries)}")
' "$trace_id"
}

# loki_has_lines LOKI_URL SERVICE START_NS: true when SERVICE has a line since START_NS.
loki_has_lines() {
  local count
  count="$(loki_entries "$1" "{service_name=\"$2\"}" "$3" 1 \
    | python3 -c 'import json, sys; raw = sys.stdin.read().strip(); print(len(json.loads(raw)) if raw else 0)')"
  [ "${count:-0}" -gt 0 ]
}

# loki_leak_check LOKI_URL START_NS TEXT: prints "ok <n>" when no line since
# START_NS contains TEXT or a bearer token, in its text, labels or metadata.
# Fails on a full page (5000, Loki's default max_entries_limit_per_query), so a
# truncated window can't pass.
loki_leak_check() {
  local loki="$1" start="$2" text="$3"
  loki_entries "$loki" '{service_name=~"opencg-.+"}' "$start" 5000 | python3 -c '
import json, re, sys
raw = sys.stdin.read().strip()
if not raw:
    print("Loki query failed")
    raise SystemExit(0)
entries = json.loads(raw)
if len(entries) >= 5000:
    print(f"{len(entries)} lines: the window was truncated, cannot prove no leak")
    raise SystemExit(0)
text = sys.argv[1].lower()
bearer = re.compile(r"(?i)bearer [a-z0-9._~+/=-]{20,}")
for entry in entries:
    blob = entry["line"] + " " + json.dumps(entry["labels"], ensure_ascii=False)
    service = entry["labels"].get("service_name")
    if text in blob.lower():
        print(f"{service} logged the query text (a line or its metadata)")
        raise SystemExit(0)
    if bearer.search(blob):
        print(f"{service} logged a bearer token")
        raise SystemExit(0)
print(f"ok {len(entries)}")
' "$text"
}

# grafana_loki_wiring_check GRAFANA_URL PASSWORD: prints "ok" when the Loki
# datasource links trace_id to Tempo with the literal ${__value.raw}, and Tempo
# links traces to Loki with a custom query holding the literal ${__trace.traceId}.
grafana_loki_wiring_check() {
  local grafana="$1" password="$2" loki tempo
  loki="$(curl -fsS -u "admin:$password" "$grafana/api/datasources/uid/opencg-loki" 2>/dev/null || true)"
  tempo="$(curl -fsS -u "admin:$password" "$grafana/api/datasources/uid/opencg-tempo" 2>/dev/null || true)"
  LOKI_DS="$loki" TEMPO_DS="$tempo" python3 -c '
import json, os
try:
    loki = json.loads(os.environ["LOKI_DS"])
    tempo = json.loads(os.environ["TEMPO_DS"])
except Exception:
    print("could not read the opencg-loki or opencg-tempo datasource")
    raise SystemExit(0)
fields = (loki.get("jsonData") or {}).get("derivedFields") or []
link = [
    f for f in fields
    if f.get("matcherType") == "label"
    and f.get("matcherRegex") == "trace_id"
    and f.get("datasourceUid") == "opencg-tempo"
]
t2l = (tempo.get("jsonData") or {}).get("tracesToLogsV2") or {}
if not link:
    print("opencg-loki has no trace_id label-matcher link to opencg-tempo")
elif link[0].get("url") != "${__value.raw}":
    url = link[0].get("url")
    print(f"opencg-loki trace link url is {url!r}, want the literal ${{__value.raw}}")
elif t2l.get("datasourceUid") != "opencg-loki":
    print("opencg-tempo has no traces-to-logs link to opencg-loki")
elif t2l.get("customQuery") is not True or t2l.get("filterByTraceID") is not False:
    custom, by_trace = t2l.get("customQuery"), t2l.get("filterByTraceID")
    print(f"opencg-tempo traces-to-logs: customQuery={custom} filterByTraceID={by_trace}")
elif "${__trace.traceId}" not in (t2l.get("query") or ""):
    query = t2l.get("query")
    print(f"opencg-tempo traces-to-logs query lacks the literal ${{__trace.traceId}}: {query!r}")
else:
    print("ok")
'
}

# prom_rule_group_check PROMETHEUS_URL GROUP EXPECTED_COUNT: prints "ok <count>"
# when Prometheus lists rule group GROUP with EXPECTED_COUNT alerting rules,
# every rule with health == "ok".
prom_rule_group_check() {
  local prom="$1" group="$2" expected="$3" payload
  payload="$(curl -fsS "$prom/api/v1/rules?type=alert" 2>/dev/null || true)"
  printf '%s' "$payload" | python3 -c '
import json, sys
group_name, expected = sys.argv[1], int(sys.argv[2])
try:
    data = json.load(sys.stdin)
except Exception:
    print("could not decode Prometheus /api/v1/rules response")
    raise SystemExit(0)
if data.get("status") != "success":
    print("Prometheus rules API status=%r" % (data.get("status"),))
    raise SystemExit(0)
groups = (data.get("data") or {}).get("groups") or []
matches = [g for g in groups if g.get("name") == group_name]
if not matches:
    print(f"rule group {group_name!r} is missing from Prometheus /api/v1/rules")
    raise SystemExit(0)
rules = matches[0].get("rules") or []
if len(rules) != expected:
    print(f"rule group {group_name!r} has {len(rules)} rules, expected {expected}")
    raise SystemExit(0)
unhealthy = [
    "%s:%s" % (r.get("name"), r.get("health"))
    for r in rules
    if r.get("health") != "ok"
]
if unhealthy:
    print(f"unhealthy rules in {group_name!r}: {unhealthy}")
    raise SystemExit(0)
print(f"ok {len(rules)}")
' "$group" "$expected"
}

# prom_alertmanagers_check PROMETHEUS_URL: prints "ok <count>" when Prometheus
# has at least one active Alertmanager.
prom_alertmanagers_check() {
  local prom="$1" payload
  payload="$(curl -fsS "$prom/api/v1/alertmanagers" 2>/dev/null || true)"
  printf '%s' "$payload" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    print("could not decode Prometheus /api/v1/alertmanagers response")
    raise SystemExit(0)
if data.get("status") != "success":
    print("Prometheus alertmanagers API status=%r" % (data.get("status"),))
    raise SystemExit(0)
active = (data.get("data") or {}).get("activeAlertmanagers") or []
if not active:
    print("Prometheus lists no active Alertmanagers")
    raise SystemExit(0)
print(f"ok {len(active)}")
'
}

# am_watchdog_check ALERTMANAGER_URL: prints "ok" when OpencgAlertingWatchdog
# is listed as active in Alertmanager's /api/v2/alerts.
am_watchdog_check() {
  local am="$1" payload
  payload="$(curl -fsS "$am/api/v2/alerts" 2>/dev/null || true)"
  printf '%s' "$payload" | python3 -c '
import json, sys
try:
    alerts = json.load(sys.stdin)
except Exception:
    print("could not decode Alertmanager /api/v2/alerts response")
    raise SystemExit(0)
if not isinstance(alerts, list):
    print("Alertmanager /api/v2/alerts did not return a JSON array")
    raise SystemExit(0)
if not alerts:
    print("Alertmanager returned no active alerts")
    raise SystemExit(0)
for alert in alerts:
    labels = alert.get("labels") or {}
    state = (alert.get("status") or {}).get("state")
    if labels.get("alertname") == "OpencgAlertingWatchdog" and state == "active":
        print("ok")
        raise SystemExit(0)
print("OpencgAlertingWatchdog not active in Alertmanager")
'
}

# am_leak_check ALERTMANAGER_URL QUERY_TEXT: prints "ok <count>" when Alertmanager
# holds active alerts and none of their labels or annotations contains QUERY_TEXT
# or "Bearer ".
am_leak_check() {
  local am="$1" text="$2" payload
  payload="$(curl -fsS "$am/api/v2/alerts" 2>/dev/null || true)"
  printf '%s' "$payload" | python3 -c '
import json, sys
needle = sys.argv[1].lower()
try:
    alerts = json.load(sys.stdin)
except Exception:
    print("could not decode Alertmanager /api/v2/alerts response")
    raise SystemExit(0)
if not isinstance(alerts, list):
    print("Alertmanager /api/v2/alerts did not return a JSON array")
    raise SystemExit(0)
if not alerts:
    print("Alertmanager returned no active alerts")
    raise SystemExit(0)
for alert in alerts:
    name = (alert.get("labels") or {}).get("alertname", "<unknown>")
    blob = json.dumps(
        {"labels": alert.get("labels") or {}, "annotations": alert.get("annotations") or {}},
        ensure_ascii=False,
    )
    if needle in blob.lower():
        print(f"alert {name} leaked query text")
        raise SystemExit(0)
    if "Bearer " in blob or "bearer " in blob.lower():
        print(f"alert {name} leaked a Bearer token")
        raise SystemExit(0)
print(f"ok {len(alerts)}")
' "$text"
}

# grafana_alertmanager_check GRAFANA_URL PASSWORD: prints "ok" when Grafana
# provisions the `opencg-alertmanager` datasource pointing at Alertmanager.
grafana_alertmanager_check() {
  local grafana="$1" password="$2" payload
  payload="$(curl -fsS -u "admin:$password" "$grafana/api/datasources/uid/opencg-alertmanager" 2>/dev/null || true)"
  printf '%s' "$payload" | python3 -c '
import json, sys
try:
    ds = json.load(sys.stdin)
except Exception:
    print("could not read the opencg-alertmanager datasource")
    raise SystemExit(0)
jd = ds.get("jsonData") or {}
if ds.get("uid") != "opencg-alertmanager":
    print("unexpected datasource uid %r" % (ds.get("uid"),))
elif ds.get("type") != "alertmanager":
    print("opencg-alertmanager type is %r, want alertmanager" % (ds.get("type"),))
elif ds.get("url") != "http://alertmanager:9093":
    print("opencg-alertmanager url is %r, want http://alertmanager:9093" % (ds.get("url"),))
elif jd.get("implementation") != "prometheus":
    print("opencg-alertmanager implementation is %r, want prometheus" % (jd.get("implementation"),))
elif jd.get("handleGrafanaManagedAlerts") is not False:
    print("opencg-alertmanager must set handleGrafanaManagedAlerts=false")
else:
    print("ok")
'
}
