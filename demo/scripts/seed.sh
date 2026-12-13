#!/usr/bin/env bash
# make demo-seed PACK=wealth|payments|retail|all [CORPUS=juniper-bay[@<version>]]
#
# 1. Demo roles, personas and service accounts in the bundled Keycloak (idempotent;
#    a re-run also removes demo roles a persona should no longer have).
# 2. Ingests demo/packs/group/internal once, then each pack's public, internal and
#    confidential folders as separate runs (confidential as confidential:<pack>).
# 3. Restores the concepts a previous demo-reset tombstoned in the selected packs.
# 4. With CORPUS (or CORPUS_DIR), loads the bulk corpus after the packs: a pinned,
#    checksum-verified release (demo/corpora.json), one ingest run per
#    corpus/<division>/<class>/ folder, text extraction off unless CORPUS_EXTRACT=1.
# With PUBLIC_SET=<name>[@<version>] (a public benchmark set, demo/public-sets.json),
# steps 2 and 3 are skipped: the set is prepared and checked first, the stack must hold
# nothing else, and the set is ingested once as public with text extraction off.
# Runs only with OPENCG__ENVIRONMENT=dev. DEMO_STUB=1 uses the smoke chat stub.
set -euo pipefail
# shellcheck source=demo/scripts/common.sh
source "$(cd "$(dirname "$0")" && pwd)/common.sh"

require_dev
select_packs "${1:-${PACK:-all}}"

# A public set is seeded alone (no packs, no corpus): check and prepare it before
# anything changes, so a bad version, a checksum or a crowded stack stops the seed.
if [ -n "${PUBLIC_SET:-}" ]; then
  [ -z "${CORPUS:-}${CORPUS_DIR:-}" ] || die "PUBLIC_SET can't be combined with CORPUS or CORPUS_DIR"
  [ "${1:-${PACK:-all}}" = all ] || die "PUBLIC_SET seeds no pack; leave PACK out"
  public_vars="$("${PUBLIC_PY[@]}" prepare "$PUBLIC_SET")" || die "public set not prepared"
  eval "$public_vars"
  check_public_alone "$PUBLIC_NAME"
fi

# Resolve, download and verify the corpus first, so a bad version or checksum stops
# the seed before anything changes.
if [ -n "${CORPUS:-}${CORPUS_DIR:-}" ]; then
  corpus_vars="$("${CORPUS_PY[@]}" prepare)" || die "corpus not loaded"
  eval "$corpus_vars"
fi

# Read demo/personas.json once, in this shell, so a missing or malformed file stops
# the script (a python3 inside < <(...) would fail silently).
PERSONAS_TSV="$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
for r in d["roles"]:
    print("role", r["name"], r["description"], sep="\t")
for p in d["personas"]:
    print("persona", p["username"], p["first"], p["last"], " ".join(p["roles"]), sep="\t")
for s in d["service_accounts"]:
    print("service", s["client_id"], " ".join(s["roles"]), sep="\t")
' "$DEMO/personas.json")"
# rows_of KIND: the personas.json rows of one kind, without the kind column.
rows_of() { awk -v k="$1" 'index($0, k "\t") == 1 { print substr($0, length(k) + 2) }' <<<"$PERSONAS_TSV"; }
# The demo domain roles (personas.json "roles"), and every role the demo assigns.
# Only these managed roles are ever removed from a persona or service account.
DOMAIN_ROLES="$(rows_of role | cut -f1 | tr '\n' ' ')"
MANAGED_ROLES="$(
  {
    rows_of role | cut -f1
    rows_of persona | cut -f4 | tr ' ' '\n'
    rows_of service | cut -f2 | tr ' ' '\n'
  } | sort -u | tr '\n' ' '
)"
[ -n "${DOMAIN_ROLES// /}" ] || die "demo/personas.json lists no roles"

# --- Keycloak -----------------------------------------------------------------
role_rep() { kcadm get "roles/$1" -r opencg 2>/dev/null; }
json_names() { python3 -c 'import json, sys; [print(r["name"]) for r in json.load(sys.stdin)]'; }
has_word() { case " $2 " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

ensure_roles() {
  local name description scope_id missing
  while IFS=$'\t' read -r name description; do
    if ! role_rep "$name" >/dev/null; then
      kcadm create roles -r opencg -s "name=$name" -s "description=$description" >/dev/null
      say "role $name created"
    fi
  done < <(rows_of role)
  # The opencg client scope only puts mapped roles into tokens (fullScopeAllowed is
  # off), so the demo roles must be added to its scope mappings. Only the missing
  # ones are added, and a failure stops the seed: otherwise tokens would silently
  # lack the domain roles.
  scope_id="$(kcadm get client-scopes -r opencg --fields id,name --format csv --noquotes | awk -F, '$2=="opencg"{print $1}')"
  [ -n "$scope_id" ] || die "client scope 'opencg' not found in the realm"
  missing="$(kcadm get "client-scopes/$scope_id/scope-mappings/realm" -r opencg | json_names |
    python3 -c 'import sys; have = set(sys.stdin.read().split()); print(" ".join(r for r in sys.argv[1].split() if r not in have))' "$DOMAIN_ROLES")"
  if [ -n "$missing" ]; then
    kcadm get roles -r opencg | python3 -c '
import json, sys
want = sys.argv[1].split()
reps = [r for r in json.load(sys.stdin) if r["name"] in want]
if len(reps) != len(want):
    sys.exit("roles missing from the realm: " + " ".join(sorted(set(want) - {r["name"] for r in reps})))
print(json.dumps(reps))' "$missing" | "${COMPOSE[@]}" exec -T keycloak sh -c 'cat >/tmp/demo-roles.json'
    kcadm create "client-scopes/$scope_id/scope-mappings/realm" -r opencg -f /tmp/demo-roles.json >/dev/null ||
      die "adding $missing to the opencg client scope failed"
    say "added $missing to the opencg token scope"
  fi
}

user_id() { kcadm get users -r opencg -q "username=$1" -q exact=true --fields id --format csv --noquotes | head -n1; }

# sync_roles USERNAME "ROLE ...": give the user every listed role, and remove any
# other managed demo role (a stale or test grant from an earlier seed).
sync_roles() {
  local user="$1" want="$2" id have role
  id="$(user_id "$user")"
  [ -n "$id" ] || die "Keycloak user $user not found"
  have="$(kcadm get "users/$id/role-mappings/realm" -r opencg | json_names | tr '\n' ' ')"
  for role in $want; do
    has_word "$role" "$have" || kcadm add-roles -r opencg --uusername "$user" --rolename "$role" >/dev/null
  done
  for role in $have; do
    if has_word "$role" "$MANAGED_ROLES" && ! has_word "$role" "$want"; then
      kcadm remove-roles -r opencg --uusername "$user" --rolename "$role" >/dev/null
      say "removed stale role $role from $user"
    fi
  done
}

ensure_personas() {
  local password username first last roles id
  password="$(cfg OPENCG__DEMO__PASSWORD "")"
  [ -n "$password" ] || die "OPENCG__DEMO__PASSWORD is not set (see .env.keycloak.example; it belongs in .env.keycloak)"
  while IFS=$'\t' read -r username first last roles; do
    id="$(user_id "$username")"
    if [ -z "$id" ]; then
      kcadm create users -r opencg -s "username=$username" -s enabled=true -s emailVerified=true \
        -s "email=$username@demo.invalid" -s "firstName=$first" -s "lastName=$last" >/dev/null
      say "persona $username created"
    fi
    # The password goes in on stdin, never into a file or onto our command line,
    # and a failed admin login or set-password fails the seed.
    printf '%s' "$password" | "${COMPOSE[@]}" exec -T keycloak sh -c '
      set -eu
      pw="$(cat)"
      /opt/keycloak/bin/kcadm.sh config credentials --config /tmp/kcadm.config --server http://localhost:8080 \
        --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" </dev/null >/dev/null 2>&1
      /opt/keycloak/bin/kcadm.sh set-password --config /tmp/kcadm.config -r opencg --username "$1" --new-password "$pw" </dev/null >/dev/null' \
      sh "$username" || die "setting the password for $username failed"
    sync_roles "$username" "$roles"
  done < <(rows_of persona)
}

ensure_service_accounts() {
  local client roles id
  while IFS=$'\t' read -r client roles; do
    id="$(kcadm get clients -r opencg -q "clientId=$client" --fields id --format csv --noquotes | head -n1)"
    if [ -z "$id" ]; then
      kcadm create clients -r opencg -s "clientId=$client" -s enabled=true -s publicClient=false \
        -s serviceAccountsEnabled=true -s standardFlowEnabled=false -s directAccessGrantsEnabled=false \
        -s fullScopeAllowed=false -s 'description=openCG demo service account (dev only)' >/dev/null
      say "service account $client created"
    fi
    sync_roles "service-account-$client" "$roles"
  done < <(rows_of service)
}

# --- Ingestion ----------------------------------------------------------------
INGEST_ENV=()
if [ "${DEMO_STUB:-0}" = "1" ]; then
  INGEST_ENV=(
    -e OPENCG__PROVIDERS__CHAT__ADAPTER=ollama
    -e OPENCG__PROVIDERS__CHAT__BASE_URL=http://smoke-chat:11434
    -e OPENCG__PROVIDERS__CHAT__PROVIDER=ollama
    -e OPENCG__PROVIDERS__CHAT__MODEL=smoke-chat
    -e OPENCG__PROVIDERS__CHAT__API_KEY=
  )
elif [ -z "$(cfg OPENCG__PROVIDERS__CHAT__API_KEY "")" ]; then
  say "no OPENCG__PROVIDERS__CHAT__API_KEY: documents ingest and retrieval works, but the knowledge graph gets no extracted concepts"
fi

# Corpus extraction, settled before anything changes: off unless CORPUS_EXTRACT=1.
# With it on, the estimate uses the settings the ingest runs will see (opencg.yaml
# and the environment, inside the ingestion container), and stops if they turn
# extraction off.
CORPUS_ENV=()
if [ -n "${CORPUS_LABEL:-}" ]; then
  "${COMPOSE[@]}" exec -T ingestion test -d "/opt/opencg/demo-corpus/$CORPUS_REL/corpus" </dev/null ||
    die "the ingestion container can't see demo/.corpus; restart the stack with make demo-up"
  if [ "${CORPUS_EXTRACT:-0}" = "1" ]; then
    extraction="$("${COMPOSE[@]}" exec -T ${INGEST_ENV[@]+"${INGEST_ENV[@]}"} ingestion \
      uv run -q --package opencg-ingestion python -c '
from opencg_shared import load_config
c = load_config()
print("on" if c.providers.extraction.enabled else "off", c.providers.chat.provider, c.providers.chat.model, sep="\t")
' </dev/null)" || die "reading the ingestion service's extraction settings failed"
    IFS=$'\t' read -r extract_state extract_provider extract_model <<<"$extraction"
    "${CORPUS_PY[@]}" estimate "$DEMO/.corpus/$CORPUS_REL" "$extract_state" "$extract_provider" "$extract_model"
    sleep 10 # time to read the estimate and stop
  else
    CORPUS_ENV=(-e OPENCG__PROVIDERS__EXTRACTION__ENABLED=false)
    say "corpus: knowledge-graph text extraction off (CORPUS_EXTRACT=1 turns it on)"
  fi
fi

# ingest_folder PACK CLASS: copy the folder to /tmp, commit it, ingest it.
ingest_folder() {
  local pack="$1" class="$2" classification
  classification="$(classification_of "$pack" "$class")"
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    src=/opt/opencg/demo-packs/$1/$2
    dst=/tmp/opencg-demo-$1-$2
    [ -d "$src" ] || { echo "missing $src" >&2; exit 1; }
    rm -rf "$dst" && cp -R "$src" "$dst"
    git -C "$dst" init -q
    git -C "$dst" config user.name "openCG Demo"
    git -C "$dst" config user.email "demo@localhost"
    git -C "$dst" add . && git -C "$dst" commit -qm "demo pack $1/$2"
  ' sh "$pack" "$class" </dev/null
  local log
  log="$(mktemp)"
  if ! "${COMPOSE[@]}" exec -T ${INGEST_ENV[@]+"${INGEST_ENV[@]}"} ingestion \
    uv run --package opencg-ingestion python -m opencg_ingestion.cli git "/tmp/opencg-demo-$pack-$class" \
    --classification "$classification" >"$log" 2>&1 </dev/null; then
    tail -n 30 "$log" >&2
    rm -f "$log"
    die "ingesting $pack/$class failed"
  fi
  rm -f "$log"
  say "ingested $pack/$class as $classification"
}

# restore_reset_concepts: put the concepts demo-reset tombstoned in the selected
# packs back in the state they had, through the pipeline API so each restore is
# audited. Re-ingesting deliberately leaves a tombstoned concept alone (a reviewer
# may have removed it), so only concepts whose latest audit row is demo-reset's
# tombstone are touched.
restore_reset_concepts() {
  local in_packs="" pack rows header id from action n=0
  for pack in "${SELECTED[@]}"; do
    in_packs="${in_packs:+$in_packs OR }$(pack_uri_sql "$pack" e.source_uri)"
  done
  rows="$(sql "SELECT c.concept_id, last.from_state
    FROM (SELECT DISTINCT ON (target_id) target_id, from_state, to_state, reason
          FROM opencg.graph_audit_log WHERE target_kind = 'concept'
          ORDER BY target_id, id DESC) last
    JOIN opencg.concept c ON c.concept_id::text = last.target_id
    JOIN opencg.entity e ON e.entity_id = c.source_entity_id
    WHERE c.state = 'tombstoned' AND last.to_state = 'tombstoned'
      AND last.reason = '$DEMO_RESET_REASON' AND ($in_packs)")"
  [ -n "$rows" ] || return 0
  header="$(mktemp)"
  (umask 077 && printf 'authorization: Bearer %s\n' "$(client_token opencg-demo-admin)" >"$header")
  while IFS='|' read -r id from; do
    if [ "$from" = "confirmed" ]; then action=promote; else action=demote; fi
    curl -fsS -o /dev/null -X POST -H @"$header" -H 'content-type: application/json' \
      -d '{"reason":"demo-seed"}' "$PIPELINE_URL/graph/concepts/$id/$action" ||
      { rm -f "$header"; die "restoring concept $id failed"; }
    n=$((n + 1))
  done <<<"$rows"
  rm -f "$header"
  say "$n concept(s) restored from demo-reset"
}

# OPA reads its data only at start, and only the demo overlay loads the demo
# domains (infra/opa/demo/), so recreate it with the overlay and check it took.
"${COMPOSE[@]}" up -d --wait --no-deps --force-recreate opa >/dev/null
check_demo_policy
say "OPA reloaded (demo confidential domains)"

say "Keycloak: demo roles, personas and service accounts"
ensure_roles
ensure_personas
ensure_service_accounts

# --- Optional per-persona dev API keys (DEMO_API_KEYS=1) -------------------------
# Raw keys go to demo/.persona-keys (mode 600, gitignored), never to the terminal;
# only their SHA-256 goes to demo/.api-keys.json, which pipeline and mcp-server load
# at start, so both are restarted. A persona's existing key is kept, so tools that
# already use it keep working; delete demo/.persona-keys to rotate them all.
ensure_api_keys() {
  python3 - "$DEMO/personas.json" "$DEMO/.api-keys.json" "$DEMO/.persona-keys" <<'PY'
import hashlib, json, os, secrets, sys
personas, hashes_path, raw_path = sys.argv[1:]
existing = {}
if os.path.exists(raw_path):
    for line in open(raw_path):
        name, sep, value = line.strip().partition("=")
        if sep and value.startswith("ock_"):
            existing[name] = value
entries, lines = [], []
for p in json.load(open(personas))["personas"]:
    raw = existing.get(p["username"]) or "ock_" + secrets.token_urlsafe(32)
    entries.append({"name": f"demo-{p['username']}", "key_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                    "principal": p["username"], "roles": p["roles"]})
    lines.append(f"{p['username']}={raw}")
with open(hashes_path, "w") as f:  # rewrite in place: the bind mount follows the inode
    json.dump(entries, f, indent=2)
fd = os.open(raw_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("\n".join(lines) + "\n")
os.chmod(raw_path, 0o600)  # O_CREAT's mode only applies to a new file
PY
  "${COMPOSE[@]}" restart pipeline mcp-server >/dev/null
  say "persona API keys in demo/.persona-keys (dev only; existing keys kept; pipeline and mcp-server restarted)"
}
if [ "${DEMO_API_KEYS:-0}" = "1" ]; then
  ensure_api_keys
fi

if [ -z "${PUBLIC_SET:-}" ]; then
  ingest_folder group internal
  for pack in "${SELECTED[@]}"; do
    for class in "${CLASSES[@]}"; do
      ingest_folder "$pack" "$class"
    done
  done
  restore_reset_concepts
fi

# --- Public benchmark set (add-public-benchmarks) -------------------------------------
# Extraction is always off: it would call the chat model on every chunk.
if [ -n "${PUBLIC_SET:-}" ]; then
  rm -f "$CORPUS_SEEDED" # the stack holds no Juniper Bay corpus now
  "${COMPOSE[@]}" exec -T ingestion test -d "/opt/opencg/demo-corpus/$PUBLIC_REL/docs" </dev/null ||
    die "the ingestion container can't see demo/.corpus; restart the stack with make demo-up"
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    src=/opt/opencg/demo-corpus/$1/docs
    dst=/tmp/opencg-public-$2
    rm -rf "$dst" && cp -R "$src" "$dst"
    git -C "$dst" init -q
    git -C "$dst" config user.name "openCG Demo"
    git -C "$dst" config user.email "demo@localhost"
    git -C "$dst" add . && git -C "$dst" commit -qm "public set $2"
  ' sh "$PUBLIC_REL" "$PUBLIC_NAME" </dev/null
  started=$SECONDS
  log="$(mktemp)"
  if ! "${COMPOSE[@]}" exec -T ${INGEST_ENV[@]+"${INGEST_ENV[@]}"} -e OPENCG__PROVIDERS__EXTRACTION__ENABLED=false ingestion \
    uv run --package opencg-ingestion python -m opencg_ingestion.cli git "/tmp/opencg-public-$PUBLIC_NAME" \
    --classification public >"$log" 2>&1 </dev/null; then
    tail -n 30 "$log" >&2
    rm -f "$log"
    die "ingesting public set $PUBLIC_LABEL failed"
  fi
  rm -f "$log"
  check_public_counts "$PUBLIC_NAME" "$PUBLIC_COUNT"
  say "public set $PUBLIC_LABEL loaded in $(((SECONDS - started) / 60))m$(((SECONDS - started) % 60))s"
  echo "✓ public set seeded: $PUBLIC_LABEL. Run it with make bench-public SET=$PUBLIC_NAME (docs/BENCHMARK.md)."
  exit 0
fi

# --- Bulk corpus (add-demo-corpus) ------------------------------------------------
# ingest_corpus_folder DIVISION CLASS: like ingest_folder, from the mounted corpus.
ingest_corpus_folder() {
  local division="$1" class="$2" classification log
  classification="$(classification_of "$division" "$class")"
  "${COMPOSE[@]}" exec -T ingestion sh -c '
    set -eu
    src=/opt/opencg/demo-corpus/$1/corpus/$2/$3
    dst=/tmp/opencg-corpus-$2-$3
    [ -d "$src" ] || { echo "missing $src" >&2; exit 1; }
    rm -rf "$dst" && cp -R "$src" "$dst"
    git -C "$dst" init -q
    git -C "$dst" config user.name "openCG Demo"
    git -C "$dst" config user.email "demo@localhost"
    git -C "$dst" add . && git -C "$dst" commit -qm "demo corpus $2/$3"
  ' sh "$CORPUS_REL" "$division" "$class" </dev/null
  log="$(mktemp)"
  if ! "${COMPOSE[@]}" exec -T ${INGEST_ENV[@]+"${INGEST_ENV[@]}"} ${CORPUS_ENV[@]+"${CORPUS_ENV[@]}"} ingestion \
    uv run --package opencg-ingestion python -m opencg_ingestion.cli git "/tmp/opencg-corpus-$division-$class" \
    --classification "$classification" >"$log" 2>&1 </dev/null; then
    tail -n 30 "$log" >&2
    rm -f "$log"
    die "ingesting corpus $division/$class failed"
  fi
  rm -f "$log"
  say "ingested corpus $division/$class as $classification"
}

if [ -n "${CORPUS_LABEL:-}" ]; then
  read -r -a corpus_divisions <<<"$CORPUS_DIVISIONS"
  # Until this load succeeds, the stack holds no recorded corpus (see corpus-smoke.sh).
  rm -f "$CORPUS_SEEDED"
  started=$SECONDS
  for division in "${corpus_divisions[@]}"; do
    for class in "${CLASSES[@]}"; do
      ingest_corpus_folder "$division" "$class"
    done
  done
  check_corpus_counts
  printf '%s\n' "$CORPUS_REL" >"$CORPUS_SEEDED.tmp" && mv "$CORPUS_SEEDED.tmp" "$CORPUS_SEEDED"
  say "corpus $CORPUS_LABEL loaded in $(((SECONDS - started) / 60))m$(((SECONDS - started) % 60))s"
  [ "$CORPUS_PINNED" = 1 ] || say "corpus came from CORPUS_DIR: not a pinned release"
fi

echo "✓ demo seeded: ${SELECTED[*]}${CORPUS_LABEL:+ + corpus $CORPUS_LABEL}. Sign in as demo-advisor, demo-payments-ops, demo-branch, demo-compliance or demo-reader (password: OPENCG__DEMO__PASSWORD in .env.keycloak). See docs/DEMO.md."
