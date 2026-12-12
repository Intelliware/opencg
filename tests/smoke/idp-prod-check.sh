#!/usr/bin/env bash
# make idp-prod-check: prove the bundled Keycloak refuses anonymous client
# registration when its realm is imported for production, and when
# OPENCG__ENVIRONMENT is unset, while administrators can still register clients.
#
# Each run starts a throwaway Postgres and Keycloak in its own compose project,
# named with a random suffix so two checks on one Docker host never share one,
# on free host ports, from a generated env file in a temporary directory. It
# never reads the repository's .env or .env.keycloak and never touches the dev
# stack, so it runs beside one, and on a fresh clone with neither file.
#
#   1. Fresh mode-600 env files (the .env / .env.keycloak split) with generated
#      secrets and no dev-only-* values.
#   2. Compose runs with the caller's OPENCG__*, KC_* and COMPOSE_* variables
#      removed, so none of them (or COMPOSE_PROFILES, COMPOSE_PROJECT_NAME) leaks in.
#   3. An override clears every openCG service's env_file (`!override`, Compose
#      2.24.4+; compose reads them even for services it never starts) and builds
#      Postgres from this checkout under a tag of its own run, so neither the dev
#      stack's opencg/postgres-age:local nor another check's image is retagged.
#      Only postgres and keycloak start.
#   4. Assertions, each independent: the realm was freshly imported; the
#      entrypoint logged registration off; five anonymous requests (a localhost
#      redirect URI, and a no-URI client-credentials client, on the OpenID
#      Connect and the native endpoint, and a SAML entity descriptor with a
#      localhost ACS URL on the SAML endpoint) get 403 from the Max Clients Limit; the
#      realm's client count is unchanged; an administrator creates a public
#      client with PKCE S256; an initial access token registers a client.
#   5. Teardown with both profiles and -v, after each run and on exit, then a
#      look for any container, volume or network still labelled with the
#      project (compose can warn and exit 0). The run's Postgres tag is removed
#      on exit. A failed teardown fails the check and prints what finishes it.
#
# The admin token and the initial access token go through mode-600 header
# files, the admin password through a mode-600 file read by curl; none is ever
# on a command line or printed.
#
# Environment: IDP_PROD_CHECK_DOCKER (the docker command; tests point it at a
# stub), IDP_PROD_CHECK_TIMEOUT_SECONDS (Keycloak readiness, default 240),
# IDP_PROD_CHECK_ENVIRONMENTS (default "production unset").
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DOCKER="${IDP_PROD_CHECK_DOCKER:-docker}"
TIMEOUT="${IDP_PROD_CHECK_TIMEOUT_SECONDS:-240}"
ENVIRONMENTS="${IDP_PROD_CHECK_ENVIRONMENTS:-production unset}"
MIN_COMPOSE=2.24.4
PUBLIC_URL=https://keycloak.idp-prod-check.invalid
PROJECT_PREFIX=opencg-idp-prod-check
LOCAL_URI=http://localhost:33418/callback

pass() { printf '✓ %s\n' "$*"; }
bad() {
  printf '✗ %s\n' "$*" >&2
  FAILURES=$((FAILURES + 1))
}
die() {
  printf '✗ %s\n' "$*" >&2
  exit 1
}
FAILURES=0

# version_ge A B: A >= B for dotted numeric versions (a leading v is ignored).
version_ge() {
  local a="${1#v}" b="${2#v}" i x y
  local -a av bv
  IFS=. read -r -a av <<<"${a%%[-+]*}"
  IFS=. read -r -a bv <<<"${b%%[-+]*}"
  for i in 0 1 2; do
    x="${av[i]:-0}" y="${bv[i]:-0}"
    [[ "$x" =~ ^[0-9]+$ && "$y" =~ ^[0-9]+$ ]] || return 1
    ((10#$x > 10#$y)) && return 0
    ((10#$x < 10#$y)) && return 1
  done
  return 0
}

compose_version="$("$DOCKER" compose version --short 2>/dev/null)" ||
  die "docker compose is not available"
version_ge "$compose_version" "$MIN_COMPOSE" ||
  die "docker compose $compose_version is too old: the env_file override needs $MIN_COMPOSE or later"
command -v python3 >/dev/null || die "python3 is required"
command -v curl >/dev/null || die "curl is required"
RUN_ID="$(python3 -c 'import secrets; print(secrets.token_hex(4))')" || die "python3 could not make a run ID"
POSTGRES_IMAGE="opencg/postgres-age:idp-prod-check-$RUN_ID"

WORK="$(mktemp -d)" && [ -d "$WORK" ] || die "could not create a temporary directory"
chmod 700 "$WORK"
PROJECTS=()
# Projects already torn down, so cleanup only retries the others.
DOWN=" "

# docker_ ARGS...: docker with the caller's OPENCG__*, KC_* and COMPOSE_*
# variables removed.
docker_() {
  (
    local name
    while IFS= read -r name; do
      case "$name" in OPENCG__* | KC_* | COMPOSE_*) unset "$name" ;; esac
    done < <(compgen -e)
    "$DOCKER" "$@"
  )
}

# dc PROJECT ARGS...: docker compose for one throwaway project.
dc() {
  local project="$1" dir="$WORK/$1"
  shift
  (
    cd "$ROOT" &&
      docker_ compose -p "$project" \
        -f infra/compose/docker-compose.yml -f "$WORK/override.yml" \
        --env-file "$dir/env" --env-file "$dir/env.keycloak" \
        --profile dev --profile idp "$@"
  )
}

# leftovers PROJECT: the containers, volumes and networks still labelled with
# the compose project, one "<kind> <name>" per line; fails if docker can't list.
leftovers() {
  local label="label=com.docker.compose.project=$1" kind name names
  for kind in container volume network; do
    if [ "$kind" = container ]; then
      names="$(docker_ ps -a --filter "$label" --format '{{.Names}}')" || return 1
    else
      names="$(docker_ "$kind" ls -q --filter "$label")" || return 1
    fi
    while IFS= read -r name; do
      [ -z "$name" ] || printf '%s %s\n' "$kind" "$name"
    done <<<"$names"
  done
}

# teardown PROJECT: remove its containers, network and volumes, and check none
# is left. On failure, print what went wrong and the command that finishes the
# job, and return 1.
teardown() {
  local project="$1" log="$WORK/teardown-$1.log" left
  case "$DOWN" in *" $project "*) return 0 ;; esac
  if ! dc "$project" down -v --remove-orphans >"$log" 2>&1; then
    cat "$log" >&2
    printf '✗ could not tear down compose project %s; finish with: docker compose -p %s down -v --remove-orphans\n' \
      "$project" "$project" >&2
    return 1
  fi
  if ! left="$(leftovers "$project")"; then
    printf '✗ could not list what compose project %s left behind; check with: docker volume ls --filter label=com.docker.compose.project=%s (and docker ps -a, docker network ls)\n' \
      "$project" "$project" >&2
    return 1
  fi
  if [ -n "$left" ]; then
    cat "$log" >&2
    printf '✗ compose project %s left behind: %s; remove them with docker rm -f, docker volume rm and docker network rm\n' \
      "$project" "$(tr '\n' ',' <<<"$left" | sed 's/,$//; s/,/, /g')" >&2
    return 1
  fi
  DOWN="$DOWN$project "
}

# remove_image: drop this run's Postgres tag (its layers stay in the build cache).
remove_image() {
  docker_ image inspect "$POSTGRES_IMAGE" >/dev/null 2>&1 || return 0
  docker_ image rm "$POSTGRES_IMAGE" >/dev/null 2>"$WORK/image-rm.log" && return 0
  cat "$WORK/image-rm.log" >&2
  printf '✗ could not remove image %s; remove it with: docker image rm %s\n' "$POSTGRES_IMAGE" "$POSTGRES_IMAGE" >&2
  return 1
}

# The original stdout and stderr: a signal's trap can fire inside a call such
# as `dc ... >"$dir/up.log" 2>&1`, and cleanup must not report into that file.
exec 8>&1 9>&2

# Runs once, and can't be interrupted: a second Ctrl-C during `down -v` would
# otherwise leave containers, volumes and the secrets in $WORK behind.
cleanup() {
  local status=$? project
  exec 1>&8 2>&9
  trap - EXIT
  trap '' HUP INT TERM
  for project in ${PROJECTS[@]+"${PROJECTS[@]}"}; do
    teardown "$project" || [ "$status" -ne 0 ] || status=1
  done
  remove_image || [ "$status" -ne 0 ] || status=1
  rm -rf "$WORK"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

secret() { python3 -c 'import secrets; print(secrets.token_urlsafe(24))'; }

free_port() {
  python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}

cat >"$WORK/override.yml" <<YAML
# Written by tests/smoke/idp-prod-check.sh: no openCG service's env_file (the
# repository's .env) is read, and Postgres is built under this run's own tag.
services:
  postgres:
    image: $POSTGRES_IMAGE
  pipeline:
    env_file: !override []
  ingestion:
    env_file: !override []
  mcp-server:
    env_file: !override []
  admin-ui:
    env_file: !override []
YAML

# write_env DIR ENVIRONMENT KEYCLOAK_PORT POSTGRES_PORT
write_env() {
  local dir="$1" environment="$2" kc_port="$3" pg_port="$4"
  mkdir -p "$dir"
  chmod 700 "$dir"
  (
    umask 077
    {
      [ "$environment" = unset ] || printf 'OPENCG__ENVIRONMENT=%s\n' "$environment"
      printf 'OPENCG__KEYCLOAK__HOST_PORT=%s\n' "$kc_port"
      printf 'OPENCG__POSTGRES__HOST_PORT=%s\n' "$pg_port"
      printf 'OPENCG__KEYCLOAK__PUBLIC_URL=%s\n' "$PUBLIC_URL"
      printf 'OPENCG__POSTGRES__PASSWORD=%s\n' "$(secret)"
      printf 'OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=%s\n' "$(secret)"
    } >"$dir/env"
    {
      printf 'OPENCG__KEYCLOAK__DB_PASSWORD=%s\n' "$(secret)"
      printf 'OPENCG__KEYCLOAK__ADMIN_PASSWORD=%s\n' "$(secret)"
    } >"$dir/env.keycloak"
    sed -n 's/^OPENCG__KEYCLOAK__ADMIN_PASSWORD=//p' "$dir/env.keycloak" | tr -d '\n' >"$dir/admin.password"
  )
}

# keycloak_ready URL: wait until the opencg realm serves discovery (compose
# reports Keycloak healthy while the realm import is still running).
keycloak_ready() {
  local url="$1" deadline=$((SECONDS + TIMEOUT))
  while [ "$SECONDS" -lt "$deadline" ]; do
    if [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url/realms/opencg/.well-known/openid-configuration")" = 200 ]; then
      return 0
    fi
    sleep 2
  done
  return 1
}

# admin_header DIR URL: a fresh master-realm admin token in DIR/admin.header
# (master tokens live 60 s, so every admin step fetches its own).
admin_header() {
  local dir="$1" url="$2"
  (
    umask 077
    curl -fsS --max-time 15 "$url/realms/master/protocol/openid-connect/token" \
      --data-urlencode grant_type=password --data-urlencode client_id=admin-cli \
      --data-urlencode username=admin --data-urlencode "password@$dir/admin.password" |
      python3 -c 'import json, sys; print("authorization: Bearer " + json.load(sys.stdin)["access_token"])' \
        >"$dir/admin.header"
  )
}

# client_count DIR URL: the number of clients in the opencg realm.
client_count() {
  admin_header "$1" "$2" || return 1
  curl -fsS --max-time 15 -H "@$1/admin.header" \
    "$2/admin/realms/opencg/clients?briefRepresentation=true&first=0&max=100000" |
    python3 -c 'import json, sys; print(len(json.load(sys.stdin)))'
}

# register DIR URL ENDPOINT PAYLOAD [HEADER_FILE]: POST a registration request
# (XML for the SAML endpoint, JSON otherwise); print "<status> <reason>", the
# reason being Keycloak's error_description.
register() {
  local dir="$1" url="$2" endpoint="$3" payload="$4" header="${5:-}" code type=application/json
  local -a auth=()
  [ -z "$header" ] || auth=(-H "@$header")
  [ "$endpoint" != saml2-entity-descriptor ] || type=application/xml
  code="$(curl -sS --max-time 15 -o "$dir/register.json" -w '%{http_code}' \
    -H "content-type: $type" ${auth[@]+"${auth[@]}"} --data-binary "$payload" \
    "$url/realms/opencg/clients-registrations/$endpoint" || true)"
  printf '%s %s\n' "$code" "$(python3 -c '
import json, sys
try:
    body = json.load(open(sys.argv[1]))
except Exception:
    body = {}
print(body.get("error_description") or "")
' "$dir/register.json")"
}

# response_client_id DIR: the client_id in the last registration response.
response_client_id() {
  python3 -c '
import json, sys
try:
    print(json.load(open(sys.argv[1])).get("client_id") or "")
except Exception:
    pass
' "$1/register.json"
}

# admin_public_client DIR URL: create a public client with PKCE S256 through the
# admin API; print "<status> <PKCE method read back>".
admin_public_client() {
  local dir="$1" url="$2" code method client=idp-prod-check-admin-public
  admin_header "$dir" "$url" || { echo "no admin token"; return; }
  code="$(curl -sS --max-time 15 -o /dev/null -w '%{http_code}' -H "@$dir/admin.header" \
    -H 'content-type: application/json' \
    -d "{\"clientId\":\"$client\",\"publicClient\":true,\"standardFlowEnabled\":true,\"directAccessGrantsEnabled\":false,\"fullScopeAllowed\":false,\"redirectUris\":[\"$LOCAL_URI\"],\"attributes\":{\"pkce.code.challenge.method\":\"S256\"}}" \
    "$url/admin/realms/opencg/clients" || true)"
  method="$(curl -fsS --max-time 15 -H "@$dir/admin.header" "$url/admin/realms/opencg/clients?clientId=$client" |
    python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["attributes"].get("pkce.code.challenge.method", ""))' 2>/dev/null || true)"
  printf '%s %s\n' "$code" "${method:-none}"
}

OIDC_LOCAL="{\"client_name\":\"idp-prod-check-local\",\"redirect_uris\":[\"$LOCAL_URI\"],\"grant_types\":[\"authorization_code\"],\"response_types\":[\"code\"],\"token_endpoint_auth_method\":\"none\"}"
OIDC_CLIENT_CREDENTIALS='{"client_name":"idp-prod-check-cc","grant_types":["client_credentials"],"token_endpoint_auth_method":"client_secret_basic"}'
NATIVE_LOCAL="{\"redirectUris\":[\"$LOCAL_URI\"],\"publicClient\":true}"
NATIVE_CLIENT_CREDENTIALS='{"serviceAccountsEnabled":true,"publicClient":false,"standardFlowEnabled":false}'
SAML_LOCAL='<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="http://localhost:33418/idp-prod-check-saml"><md:SPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol"><md:AssertionConsumerService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="http://localhost:33418/saml/acs" index="0"/></md:SPSSODescriptor></md:EntityDescriptor>'

check_environment() {
  local environment="$1" project="$PROJECT_PREFIX-$1-$RUN_ID" dir="$WORK/$PROJECT_PREFIX-$1-$RUN_ID"
  local kc_port pg_port url logs before after result case_name endpoint payload
  kc_port="$(free_port)" && pg_port="$(free_port)" || die "no free host port"
  url="http://localhost:$kc_port"
  printf '\n▌ OPENCG__ENVIRONMENT=%s (compose project %s, Keycloak on :%s)\n' "$environment" "$project" "$kc_port"
  write_env "$dir" "$environment" "$kc_port" "$pg_port"
  PROJECTS+=("$project")

  if ! dc "$project" up -d --build postgres keycloak >"$dir/up.log" 2>&1; then
    cat "$dir/up.log" >&2
    bad "$environment: compose could not start postgres and keycloak"
    teardown "$project" || bad "$environment: teardown failed"
    return
  fi
  if ! keycloak_ready "$url"; then
    dc "$project" logs --no-color keycloak 2>&1 | tail -n 40 >&2
    bad "$environment: the opencg realm did not serve discovery within ${TIMEOUT}s"
    teardown "$project" || bad "$environment: teardown failed"
    return
  fi

  logs="$(dc "$project" logs --no-color keycloak 2>&1)"
  if grep -q "Realm 'opencg' imported" <<<"$logs" && ! grep -q "Realm 'opencg' already exists. Import skipped" <<<"$logs"; then
    pass "$environment: the realm was freshly imported"
  else
    bad "$environment: Keycloak's log does not show a fresh import of the opencg realm"
  fi
  if grep -q 'keycloak-entrypoint: realm import sets anonymous client registration off (applies on first import only' <<<"$logs"; then
    pass "$environment: the entrypoint logged that the import sets anonymous client registration off"
  else
    bad "$environment: the entrypoint did not log 'realm import sets anonymous client registration off'"
  fi

  before="$(client_count "$dir" "$url")" || { bad "$environment: cannot count the realm's clients"; before=""; }
  for case_name in openid-connect:localhost-redirect openid-connect:client-credentials default:localhost-redirect default:client-credentials saml2-entity-descriptor:localhost-acs; do
    endpoint="${case_name%%:*}"
    case "$case_name" in
      openid-connect:localhost-redirect) payload="$OIDC_LOCAL" ;;
      openid-connect:client-credentials) payload="$OIDC_CLIENT_CREDENTIALS" ;;
      default:localhost-redirect) payload="$NATIVE_LOCAL" ;;
      default:client-credentials) payload="$NATIVE_CLIENT_CREDENTIALS" ;;
      saml2-entity-descriptor:localhost-acs) payload="$SAML_LOCAL" ;;
    esac
    result="$(register "$dir" "$url" "$endpoint" "$payload")"
    case "$result" in
      "403 Policy 'Max Clients Limit' rejected"*) pass "$environment: anonymous ${case_name#*:} on /clients-registrations/$endpoint: 403 (Max Clients Limit)" ;;
      *) bad "$environment: anonymous ${case_name#*:} on /clients-registrations/$endpoint returned '${result}' (want 403 from the Max Clients Limit)" ;;
    esac
  done
  after="$(client_count "$dir" "$url")" || after=""
  if [ -n "$before" ] && [ "$before" = "$after" ]; then
    pass "$environment: the realm still holds $before clients"
  else
    bad "$environment: the realm's client count went from '${before}' to '${after}' (want unchanged)"
  fi

  result="$(admin_public_client "$dir" "$url")"
  if [ "$result" = "201 S256" ]; then
    pass "$environment: an administrator created a public client with PKCE S256 through the admin API"
  else
    bad "$environment: the admin API public client returned '${result}' (want 201, read back with PKCE S256)"
  fi

  if admin_header "$dir" "$url" &&
    (umask 077 && curl -fsS --max-time 15 -H "@$dir/admin.header" -H 'content-type: application/json' \
      -d '{"count":1,"expiration":300}' "$url/admin/realms/opencg/clients-initial-access" |
      python3 -c 'import json, sys; print("authorization: Bearer " + json.load(sys.stdin)["token"])' >"$dir/initial-access.header"); then
    result="$(register "$dir" "$url" openid-connect "$OIDC_CLIENT_CREDENTIALS" "$dir/initial-access.header")"
    case "$result" in
      "201 "*)
        if [ -n "$(response_client_id "$dir")" ]; then
          pass "$environment: a registration with an initial access token: 201 with a client_id"
        else
          bad "$environment: a registration with an initial access token returned 201 without a client_id"
        fi
        ;;
      *) bad "$environment: a registration with an initial access token returned '${result}' (want 201)" ;;
    esac
  else
    bad "$environment: the admin API did not issue an initial access token"
  fi

  teardown "$project" || bad "$environment: teardown failed"
}

for environment in $ENVIRONMENTS; do
  case "$environment" in
    production | staging | unset) check_environment "$environment" ;;
    *) die "IDP_PROD_CHECK_ENVIRONMENTS takes production, staging and unset (got '$environment')" ;;
  esac
done

echo
if [ "$FAILURES" -gt 0 ]; then
  printf '✗ idp-prod-check: %s assertion(s) failed\n' "$FAILURES" >&2
  exit 1
fi
printf '✓ idp-prod-check: anonymous client registration is off for %s\n' "$ENVIRONMENTS"
