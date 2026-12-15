#!/usr/bin/env bash
# Shared helpers for demo/scripts/{seed,reset,smoke}.sh (add-showcase-seed-packs).
# Sourced, not run. Never prints secrets.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEMO="$ROOT/demo"
PACKS=(wealth payments retail)
CLASSES=(public internal confidential)

# The Keycloak env-file preflight and its Compose-compatible parser (kenv_get).
KEYCLOAK_ENV_SCRIPT="$ROOT/scripts/keycloak-env.sh"
# shellcheck source=scripts/keycloak-env.sh
source "$KEYCLOAK_ENV_SCRIPT"

# cfg KEY DEFAULT: the shell value, else KEY in .env.keycloak (the bundled
# Keycloak's secrets, e.g. OPENCG__DEMO__PASSWORD), else KEY in .env, else
# DEFAULT. Both files are read the way Compose reads them (kenv_get: `export`,
# spaces around `=`, quotes, CRLF and inline ` #` comments; the last one wins).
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

# The demo stack: base + oidc overlay (bundled Keycloak) + demo overlay. DEMO_STUB=1
# (demo-smoke) adds the smoke overlay for its deterministic chat stub.
COMPOSE=(
  docker compose
  -f "$ROOT/infra/compose/docker-compose.yml"
  -f "$ROOT/infra/compose/docker-compose.oidc.yml"
  -f "$ROOT/infra/compose/docker-compose.demo.yml"
)
if [ "${DEMO_STUB:-0}" = "1" ]; then
  COMPOSE+=(-f "$ROOT/infra/compose/docker-compose.smoke.yml")
fi
# Keep the observability overlay if the demo was started with `make demo-up OBS=1`,
# so later compose calls don't recreate services without it.
if [ -n "$(docker ps -q --filter label=com.docker.compose.service=grafana 2>/dev/null)" ]; then
  COMPOSE+=(-f "$ROOT/infra/compose/docker-compose.observability.yml")
fi
COMPOSE+=(--env-file "$ROOT/.env")
# The bundled Keycloak's secrets, only when the file exists (compose exits on a
# missing --env-file); demo_preflight adds it after creating it.
if [ -f "$ROOT/.env.keycloak" ]; then
  COMPOSE+=(--env-file "$ROOT/.env.keycloak")
fi
COMPOSE+=(--profile dev --profile idp)

# The demo overlay mounts this file into pipeline and mcp-server, and demo/.corpus
# into ingestion; both must exist.
[ -f "$DEMO/.api-keys.json" ] || printf '[]\n' >"$DEMO/.api-keys.json"
mkdir -p "$DEMO/.corpus"
# The demo/.corpus folder of the corpus the last successful corpus seed loaded.
CORPUS_SEEDED="$DEMO/.corpus/.seeded"

# The bulk corpus helper (demo/scripts/corpus.py) needs PyYAML, so it runs with the
# workspace's Python rather than the system python3.
CORPUS_PY=(uv run -q --project "$ROOT" --package opencg-shared python "$DEMO/scripts/corpus.py")

OIDC_ISSUER="$(cfg OPENCG__KEYCLOAK__PUBLIC_URL "http://localhost:$(cfg OPENCG__KEYCLOAK__HOST_PORT 8380)")/realms/opencg"
PIPELINE_URL="http://localhost:$(cfg OPENCG__PIPELINE__HOST_PORT 8000)"

die() { echo "✗ $*" >&2; exit 1; }
say() { echo "• $*"; }

# require_dev: the environment the demo stack runs as. Compose gives every service
# ${OPENCG__ENVIRONMENT:-production}, so a shell value wins over .env even when
# empty, and empty means production (as in `make demo-up`); cfg would fall through.
require_dev() {
  local env
  if [ -n "${OPENCG__ENVIRONMENT+set}" ]; then
    env="${OPENCG__ENVIRONMENT:-production}"
  else
    env="$(cfg OPENCG__ENVIRONMENT production)"
  fi
  [ "$env" = "dev" ] || die "demo tooling runs only with OPENCG__ENVIRONMENT=dev (got '$env')"
}

# demo_preflight: for scripts that start the demo stack (demo/scripts/smoke.sh),
# after require_dev and before compose `up`. Refuses Keycloak secrets left in
# .env, creates .env.keycloak from the example (dev) and Keycloak's database; see
# scripts/keycloak-env.sh. All its output is on stderr. Never run it from a script
# that only uses a running stack: client-token.sh's stdout is a token.
demo_preflight() {
  OPENCG_ROOT="$ROOT" "$KEYCLOAK_ENV_SCRIPT" --keycloak || exit 1
  local arg
  [ -f "$ROOT/.env.keycloak" ] || return 0
  for arg in "${COMPOSE[@]}"; do
    [ "$arg" != "$ROOT/.env.keycloak" ] || return 0
  done
  COMPOSE+=(--env-file "$ROOT/.env.keycloak")
}

# select_packs ARG: set SELECTED from wealth|payments|retail|all. Runs in the
# calling shell (not a subshell), so a bad value stops the script.
select_packs() {
  case "${1:-all}" in
    all) SELECTED=("${PACKS[@]}") ;;
    wealth | payments | retail) SELECTED=("$1") ;;
    *) die "PACK must be wealth, payments, retail or all (got '$1')" ;;
  esac
}

# classification_of PACK CLASS
classification_of() {
  if [ "$2" = "confidential" ]; then printf 'confidential:%s' "$1"; else printf '%s' "$2"; fi
}

# prefix_of PACK CLASS: the source URI prefix of every entity from that folder.
prefix_of() { printf 'git://opencg-demo-%s-%s/' "$1" "$2"; }

# corpus_prefix_of DIVISION CLASS: the same for a bulk corpus folder. Distinct from
# every pack prefix, so demo-reset PACK=<pack> never selects a corpus entity.
corpus_prefix_of() { printf 'git://opencg-corpus-%s-%s/' "$1" "$2"; }

# pack_uri_sql PACK [COLUMN]: a SQL condition true only for the pack's three exact
# folder prefixes (starts_with, so no LIKE wildcards can widen the match).
pack_uri_sql() {
  local col="${2:-source_uri}" class out=""
  for class in "${CLASSES[@]}"; do
    out="${out:+$out OR }starts_with($col, '$(prefix_of "$1" "$class")')"
  done
  printf '(%s)' "$out"
}

# sql QUERY: run one query in the postgres container; tuples only, unaligned.
sql() {
  "${COMPOSE[@]}" exec -T postgres \
    sh -c 'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -c "$1"' sh "$1" </dev/null
}

# check_demo_policy: OPA grants confidential:wealth to the wealth role, which only
# the demo overlay's data (infra/opa/demo/) makes a confidential domain.
check_demo_policy() {
  curl -fsS --max-time 10 -X POST -H 'content-type: application/json' \
    -d '{"input":{"principal":{"roles":["reader","wealth"],"tenant":"default"},"candidates":[{"entity_id":"probe","classification":"confidential:wealth","tenant":"default"}]}}' \
    "http://127.0.0.1:$(cfg OPENCG__OPA__HOST_PORT 8281)/v1/data/opencg/entitlement/decisions" |
    python3 -c 'import json, sys; sys.exit(0 if json.load(sys.stdin)["result"]["decisions"]["probe"]["allow"] else 1)' ||
    die "OPA has not loaded the demo confidential domains (infra/opa/demo/); start the stack with make demo-up"
}

# DEMO_RESET_REASON tags the concept tombstones demo-reset makes, so demo-seed
# can restore exactly those (and not a concept a reviewer tombstoned).
DEMO_RESET_REASON="demo-reset"

# kcadm ARGS...: Keycloak admin CLI inside the keycloak container, logged in with
# the bootstrap admin from the container's own environment (never on our command line).
# kcadm get writes a stray blank line to stderr; real errors still come through.
kcadm() {
  "${COMPOSE[@]}" exec -T keycloak sh -c '
    /opt/keycloak/bin/kcadm.sh config credentials --config /tmp/kcadm.config \
      --server http://localhost:8080 --realm master \
      --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" >/dev/null 2>&1
    exec /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config
  ' kcadm "$@" </dev/null 2> >(grep -v '^[[:space:]]*$' >&2 || true)
}

# client_secret CLIENT_ID: a demo service account's client secret, read through
# kcadm. For a pipe only (the benchmark reads it once at start), never a terminal.
client_secret() {
  local client="$1" id
  id="$(kcadm get clients -r opencg -q "clientId=$client" --fields id --format csv --noquotes | head -n1)"
  [ -n "$id" ] || die "no Keycloak client $client; run make demo-seed first"
  kcadm get "clients/$id/client-secret" -r opencg --fields value --format csv --noquotes
}

# client_token CLIENT_ID: a client-credentials access token for a demo service
# account. The secret is read through kcadm and never printed.
client_token() {
  local client="$1" secret
  secret="$(client_secret "$client")"
  curl -fsS --max-time 15 -X POST "$OIDC_ISSUER/protocol/openid-connect/token" \
    --data-urlencode grant_type=client_credentials \
    --data-urlencode "client_id=$client" \
    --data-urlencode "client_secret=$secret" |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])'
}

# check_corpus_counts: (after corpus prepare) live corpus documents per folder and classification match
# the catalogue, and no chunk carries another classification.
check_corpus_counts() {
  local division class n want got wrong prefix expected bad=0
  expected="$("${CORPUS_PY[@]}" counts "$DEMO/.corpus/$CORPUS_REL")" || die "reading the corpus catalogue failed"
  while IFS=$'\t' read -r division class n; do
    want="$(classification_of "$division" "$class")"
    prefix="$(corpus_prefix_of "$division" "$class")"
    got="$(sql "SELECT count(DISTINCT split_part(source_uri, '#', 1)) FROM opencg.entity
                WHERE starts_with(source_uri, '$prefix') AND tombstoned_at IS NULL
                  AND classification = '$want'")"
    wrong="$(sql "SELECT count(*) FROM opencg.entity
                  WHERE starts_with(source_uri, '$prefix') AND tombstoned_at IS NULL
                    AND classification <> '$want'")"
    if [ "$got" != "$n" ] || [ "$wrong" != "0" ]; then
      echo "✗ corpus $division/$class: $got of $n documents as $want, $wrong chunk(s) misclassified" >&2
      bad=1
    fi
  done <<<"$expected"
  [ "$bad" = 0 ] || die "corpus counts don't match the catalogue"
  say "corpus counts match the catalogue"
}

# The public benchmark sets helper (demo/scripts/public_sets.py): standard library only.
PUBLIC_PY=(python3 "$DEMO/scripts/public_sets.py")

# public_prefix_of NAME: the source URI prefix of every entity from a public set.
public_prefix_of() { printf 'git://opencg-public-%s/' "$1"; }

# check_public_alone NAME: no live document outside the public set, so a public run
# can't search a pack, the corpus or another set (the benchmark refuses that stack too).
check_public_alone() {
  local others
  others="$(sql "SELECT source_uri FROM opencg.entity
                 WHERE parent_entity_id IS NULL AND tombstoned_at IS NULL
                   AND NOT starts_with(source_uri, '$(public_prefix_of "$1")')
                 ORDER BY source_uri LIMIT 5")"
  [ -z "$others" ] || die "the stack holds documents outside $1 (for example: $(tr '\n' ' ' <<<"$others")); seed a public set on a fresh stack: make down-v && make demo-up"
}

# check_public_counts NAME COUNT: (after ingest) COUNT live public documents under the
# set's prefix, and no entity there with another classification.
check_public_counts() {
  local prefix got wrong
  prefix="$(public_prefix_of "$1")"
  got="$(sql "SELECT count(DISTINCT split_part(source_uri, '#', 1)) FROM opencg.entity
              WHERE starts_with(source_uri, '$prefix') AND tombstoned_at IS NULL
                AND classification = 'public'")"
  wrong="$(sql "SELECT count(*) || ' ' || coalesce(string_agg(DISTINCT classification, ','), '')
                FROM opencg.entity
                WHERE starts_with(source_uri, '$prefix') AND tombstoned_at IS NULL
                  AND classification <> 'public'")"
  if [ "$got" != "$2" ] || [ "${wrong%% *}" != "0" ]; then
    die "public set $1: $got of $2 documents as public; ${wrong%% *} entity(ies) classified otherwise (${wrong#* })"
  fi
  say "public set $1: $got documents, all public"
}
