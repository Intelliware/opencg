#!/usr/bin/env bash
# make smoke-local-prod: check a RUNNING production-shaped local stack
# (make up-local-prod; add-local-prod-profile, design D9). Run by hand, not in CI.
#
# Self-contained: it has its own compose command for the opencg-local-prod project
# and reads settings only from .env.local-prod and .env.local-prod.keycloak (not
# lib.sh, whose helpers read the dev files). Checks:
#   1. the forced settings in each container (names only);
#   2. no published host port for the eight unpublished services;
#   3. dev users (alice, bob, carol) absent from the realm;
#   4. 401 for an MCP request without a token and with an API key;
#   5. anonymous client registration refused, and no client created;
#   6. a temporary confidential client with the `reader` role can call MCP
#      retrieve; the client is deleted in a trap, whether the check passes or not.
# The Keycloak admin password, the admin token and the temporary client's secret
# stay in mode-600 files in a temporary directory and are never printed.
#
# Environment: OPENCG_ROOT (default: this checkout), LOCAL_PROD_DOCKER and
# LOCAL_PROD_CURL (the commands; tests point them at stubs).
set -uo pipefail

ROOT="${OPENCG_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
DOCKER="${LOCAL_PROD_DOCKER:-docker}"
CURL="${LOCAL_PROD_CURL:-curl}"
APP_ENV="$ROOT/.env.local-prod"
KC_ENV="$ROOT/.env.local-prod.keycloak"
# shellcheck source=../../scripts/keycloak-env.sh
. "$ROOT/scripts/keycloak-env.sh"

FAILURES=0
pass() { printf '✓ %s\n' "$*"; }
bad() {
  printf '✗ %s\n' "$*" >&2
  FAILURES=$((FAILURES + 1))
}
die() {
  printf '✗ %s\n' "$*" >&2
  exit 1
}

[ -f "$APP_ENV" ] && [ -f "$KC_ENV" ] || die ".env.local-prod and .env.local-prod.keycloak are required (make local-prod-init)"

DC=("$DOCKER" compose -p opencg-local-prod
  -f "$ROOT/infra/compose/docker-compose.yml" -f "$ROOT/infra/compose/docker-compose.local-prod.yml"
  --env-file "$APP_ENV" --env-file "$KC_ENV" --profile dev --profile idp)

BIND="$(kenv_get "$APP_ENV" OPENCG__BIND_ADDRESS || true)"
BIND="${BIND:-127.0.0.1}"
KC_PORT="$(kenv_get "$APP_ENV" OPENCG__KEYCLOAK__HOST_PORT || true)"
KC_PORT="${KC_PORT:-8380}" # the compose default for KC_HOSTNAME and the issuer
MCP_PORT="$(kenv_get "$APP_ENV" OPENCG__MCP__HOST_PORT || true)"
MCP_PORT="${MCP_PORT:-8481}"
KC="http://$BIND:$KC_PORT"
MCP="http://$BIND:$MCP_PORT/mcp"
REALM="$KC/realms/opencg"

TMP="$(mktemp -d)"
chmod 700 "$TMP"
umask 077 # client.json and the admin files hold secrets
CLIENT_ID=""
CLIENT_UUID=""
cleanup() {
  local code=$?
  if [ -n "$CLIENT_UUID" ] && [ -f "$TMP/admin.header" ]; then
    if "$CURL" -fsS -o /dev/null -X DELETE -H "@$TMP/admin.header" "$KC/admin/realms/opencg/clients/$CLIENT_UUID"; then
      printf '✓ temporary client %s deleted\n' "$CLIENT_ID"
    else
      printf '✗ could not delete temporary client %s (id %s); delete it in the Keycloak admin console\n' "$CLIENT_ID" "$CLIENT_UUID" >&2
      code=1
    fi
  fi
  rm -rf "$TMP"
  exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# 1. Forced settings, read from each running container's environment.
container_env() { # SERVICE -> NAME=value lines (the caller only compares)
  local id
  id="$("${DC[@]}" ps -q "$1" 2>/dev/null | head -n1)"
  [ -n "$id" ] || return 1
  "$DOCKER" inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$id"
}
expect_env() { # SERVICE NAME VALUE ENVTEXT
  if printf '%s\n' "$4" | grep -qxF "$2=$3"; then
    pass "$1: $2 is $3"
  else
    bad "$1: $2 is not $3"
  fi
}
for svc in pipeline ingestion mcp-server admin-ui keycloak; do
  envtext="$(container_env "$svc")" || {
    bad "$svc: container not found (is the stack running?)"
    continue
  }
  expect_env "$svc" OPENCG__ENVIRONMENT production "$envtext"
  [ "$svc" = keycloak ] || expect_env "$svc" OPENCG__AUTH__MODE oidc "$envtext"
  case "$svc" in pipeline | ingestion | mcp-server)
    expect_env "$svc" OPENCG__AUTH__API_KEYS_FILE "" "$envtext"
    expect_env "$svc" OPENCG__MCP__HTTP_TOKEN "" "$envtext"
    ;;
  esac
done

# 2. No published port on the eight unpublished services.
for entry in postgres:5432 qdrant:6333 qdrant:6334 valkey:6379 ollama:11434 otel-collector:4318 \
  otel-collector:13133 opa:8181 pipeline:8000 ingestion:8100; do
  svc="${entry%%:*}" port="${entry##*:}"
  published="$("${DC[@]}" port "$svc" "$port" 2>/dev/null || true)"
  if [ -z "$published" ]; then
    pass "$svc: container port $port is not published"
  else
    bad "$svc: container port $port is published on the host"
  fi
done

# Admin token (admin-cli, master realm); the password is read from a file.
{ kenv_get_after "$APP_ENV" "$KC_ENV" OPENCG__KEYCLOAK__ADMIN_PASSWORD || true; } | tr -d '\n' >"$TMP/admin.password"
chmod 600 "$TMP/admin.password"
"$CURL" -fsS --max-time 15 "$KC/realms/master/protocol/openid-connect/token" \
  --data-urlencode grant_type=password --data-urlencode client_id=admin-cli \
  --data-urlencode username=admin --data-urlencode "password@$TMP/admin.password" 2>/dev/null |
  python3 -c 'import json, sys; print("authorization: Bearer " + json.load(sys.stdin)["access_token"])' \
    >"$TMP/admin.header" 2>/dev/null
chmod 600 "$TMP/admin.header"
[ -s "$TMP/admin.header" ] || die "could not get a Keycloak admin token from $KC (is the stack up?)"
admin() { "$CURL" -fsS --max-time 15 -H "@$TMP/admin.header" "$@"; }

# 3. Dev users absent.
for user in alice bob carol; do
  found="$(admin "$KC/admin/realms/opencg/users?username=$user&exact=true" 2>/dev/null)"
  if [ "$found" = "[]" ]; then pass "dev user $user is absent"; else bad "dev user $user exists or the lookup failed"; fi
done

# 4. Requests without a valid OIDC token are refused.
mcp_code() { "$CURL" -s -o /dev/null -w '%{http_code}' --max-time 15 -X POST "$MCP" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' "$@" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"local-prod-smoke","version":"0"}}}'; }
code="$(mcp_code)"
if [ "$code" = 401 ]; then pass "MCP without a token: 401"; else bad "MCP without a token returned $code (want 401)"; fi
code="$(mcp_code -H 'authorization: Bearer not-a-real-api-key' -H 'x-api-key: not-a-real-api-key')"
if [ "$code" = 401 ]; then pass "MCP with an API key: 401"; else bad "MCP with an API key returned $code (want 401)"; fi

# 5. Anonymous client registration is refused and creates nothing.
client_count() { admin "$KC/admin/realms/opencg/clients" 2>/dev/null | python3 -c 'import json, sys; print(len(json.load(sys.stdin)))'; }
before="$(client_count)"
code="$("$CURL" -s -o /dev/null -w '%{http_code}' --max-time 15 -X POST "$REALM/clients-registrations/openid-connect" \
  -H 'content-type: application/json' \
  -d '{"client_name":"local-prod-smoke-anonymous","redirect_uris":["http://localhost:33418/callback"]}')"
after="$(client_count)"
if [ "$code" = 403 ] && [ "$before" = "$after" ]; then
  pass "anonymous client registration: 403, no client created"
else
  bad "anonymous client registration returned $code (want 403; clients $before -> $after)"
fi

# 6. A temporary reader client can retrieve through MCP.
CLIENT_ID="opencg-local-prod-smoke-$$-$RANDOM"
python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' >"$TMP/client.secret"
chmod 600 "$TMP/client.secret"
python3 - "$CLIENT_ID" "$TMP/client.secret" >"$TMP/client.json" <<'PY'
import json, sys
print(json.dumps({"clientId": sys.argv[1], "enabled": True, "publicClient": False,
    "clientAuthenticatorType": "client-secret", "secret": open(sys.argv[2]).read(),
    "serviceAccountsEnabled": True, "standardFlowEnabled": False,
    "implicitFlowEnabled": False, "directAccessGrantsEnabled": False, "fullScopeAllowed": False}))
PY
admin -X POST -H 'content-type: application/json' -d "@$TMP/client.json" "$KC/admin/realms/opencg/clients" 2>/dev/null
CLIENT_UUID="$(admin "$KC/admin/realms/opencg/clients?clientId=$CLIENT_ID" 2>/dev/null |
  python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["id"])' 2>/dev/null)"
[ -n "$CLIENT_UUID" ] || die "could not create the temporary client"
pass "temporary client $CLIENT_ID created"
SA_USER="$(admin "$KC/admin/realms/opencg/clients/$CLIENT_UUID/service-account-user" |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])')"
ROLE="$(admin "$KC/admin/realms/opencg/roles/reader")"
printf '[%s]' "$ROLE" >"$TMP/role.json"
admin -X POST -H 'content-type: application/json' -d "@$TMP/role.json" \
  "$KC/admin/realms/opencg/users/$SA_USER/role-mappings/realm" 2>/dev/null || bad "could not give the client the reader role"
"$CURL" -fsS --max-time 15 "$REALM/protocol/openid-connect/token" \
  --data-urlencode grant_type=client_credentials --data-urlencode "client_id=$CLIENT_ID" \
  --data-urlencode "client_secret@$TMP/client.secret" 2>/dev/null |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"], end="")' >"$TMP/client.token" 2>/dev/null
chmod 600 "$TMP/client.token"
[ -s "$TMP/client.token" ] || die "could not get a token for the temporary client"
if MCP_TOKEN_FILE="$TMP/client.token" python3 - "$MCP" <<'PY'
import json, os, sys, urllib.error, urllib.request

url = sys.argv[1]
token = open(os.environ["MCP_TOKEN_FILE"]).read().strip()
session = None


def post(payload):
    global session
    headers = {"content-type": "application/json", "accept": "application/json, text/event-stream",
               "mcp-protocol-version": "2025-03-26", "authorization": f"Bearer {token}"}
    if session:
        headers["mcp-session-id"] = session
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            session = response.headers.get("mcp-session-id") or session
            body, ctype = response.read().decode(), response.headers.get("content-type", "")
    except (urllib.error.URLError, OSError) as exc:
        raise SystemExit(f"MCP request failed: {getattr(exc, 'code', exc.__class__.__name__)}") from None
    if "text/event-stream" in ctype:
        return [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:")]
    return [json.loads(body)] if body.strip() else []


def result(messages, request_id):
    for message in messages:
        if message.get("id") == request_id:
            if "error" in message:
                raise SystemExit("MCP error")
            return message["result"]
    raise SystemExit("no MCP response")


result(post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-03-26", "capabilities": {},
    "clientInfo": {"name": "local-prod-smoke", "version": "0"}}}), 1)
post({"jsonrpc": "2.0", "method": "notifications/initialized"})
res = result(post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
    "name": "opencg/retrieve_for_context",
    "arguments": {"query": "local-prod smoke", "top_k": 1, "token_budget": 200}}}), 2)
if res.get("isError"):
    raise SystemExit("retrieve failed")
json.loads(res["content"][0]["text"])["correlation_id"]
PY
then pass "MCP retrieve succeeded with the temporary client"; else bad "MCP retrieve with the temporary client failed"; fi

if [ "$FAILURES" -gt 0 ]; then
  printf '✗ local-prod smoke: %d check(s) failed\n' "$FAILURES" >&2
  exit 1
fi
printf '✓ local-prod smoke passed\n'
