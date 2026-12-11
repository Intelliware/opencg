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
    AUTH_HEADER_DIR="$(mktemp -d)"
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

# fixture_create RUN_ID [stub|cloud]: copy the committed fixture, stamp the run
# ID into it (the chat stub derives run-unique concept names from it) and commit.
fixture_create() {
  local run_id="$1" mode="${2:-stub}"
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    destination=$1
    run_id=$2
    rm -rf "$destination"
    cp -R /opt/opencg/smoke-fixture "$destination"
    sed -i "s/SMOKE_RUN_ID/$run_id/g" "$destination/README.md"
    if [ "$3" = "cloud" ]; then
      rm -f "$destination/context_tools.py"
    fi
    git -C "$destination" init -q
    git -C "$destination" config user.name "openCG Smoke"
    git -C "$destination" config user.email "smoke@localhost"
    git -C "$destination" add .
    git -C "$destination" commit -qm "smoke fixture"
  ' sh "$(fixture_dir "$run_id")" "$run_id" "$mode"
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

# fixture_add_phrase RUN_ID PHRASE: append a line with PHRASE to the fixture's
# README and commit, so lexical retrieval can single the copy out.
fixture_add_phrase() {
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    printf "\nPrivileged legal matter %s: settlement terms are restricted.\n" "$2" >>"$1/README.md"
    git -C "$1" add README.md
    git -C "$1" commit -qm "legal phrase"
  ' sh "$(fixture_dir "$1")" "$2"
}

# fixture_remove RUN_ID: delete the fixture copy (catalogue rows stay; every
# assertion is scoped to the run's source_uri prefix).
fixture_remove() {
  "${COMPOSE[@]}" exec -T ingestion rm -rf "$(fixture_dir "$1")" >/dev/null 2>&1 || true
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
    print(f"Prometheus rules API status={data.get(\"status\")!r}")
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
    f"{r.get(\"name\")}:{r.get(\"health\")}"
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
    print(f"Prometheus alertmanagers API status={data.get(\"status\")!r}")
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
    print(f"unexpected datasource uid {ds.get(\"uid\")!r}")
elif ds.get("type") != "alertmanager":
    print(f"opencg-alertmanager type is {ds.get(\"type\")!r}, want alertmanager")
elif ds.get("url") != "http://alertmanager:9093":
    print(f"opencg-alertmanager url is {ds.get(\"url\")!r}, want http://alertmanager:9093")
elif jd.get("implementation") != "prometheus":
    print(f"opencg-alertmanager implementation is {jd.get(\"implementation\")!r}, want prometheus")
elif jd.get("handleGrafanaManagedAlerts") is not False:
    print("opencg-alertmanager must set handleGrafanaManagedAlerts=false")
else:
    print("ok")
'
}
