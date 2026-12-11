#!/usr/bin/env bash
# make demo-smoke: seed every pack with the smoke chat stub, check each
# (pack, classification) ingested, check the split answer for every scripted
# question (domain persona sees the confidential document; demo-reader doesn't,
# and gets the internal referral), then reset, re-seed one pack to check the reset
# round trip, and reset again. Runs in the CI stack job.
set -euo pipefail
export DEMO_STUB=1
# shellcheck source=demo/scripts/common.sh
source "$(cd "$(dirname "$0")" && pwd)/common.sh"

require_dev
demo_preflight
say "Applying the demo overlay"
"${COMPOSE[@]}" up -d --wait smoke-chat ingestion pipeline keycloak >/dev/null

"$DEMO/scripts/seed.sh" all

failures=0
fail() { echo "✗ $*" >&2; failures=$((failures + 1)); }

say "Every pack folder ingested with its classification"
for pack in "${PACKS[@]}"; do
  for class in "${CLASSES[@]}"; do
    want="$(classification_of "$pack" "$class")"
    files="$(find "$DEMO/packs/$pack/$class" -name '*.md' | wc -l | tr -d ' ')"
    prefix="$(prefix_of "$pack" "$class")"
    got="$(sql "SELECT count(DISTINCT split_part(source_uri, '#', 1)) FROM opencg.entity
                WHERE starts_with(source_uri, '$prefix') AND tombstoned_at IS NULL
                  AND classification = '$want'")"
    [ "$got" -ge "$files" ] || fail "$pack/$class: $got document(s) classified $want, want $files"
    # Every chunk, not just one per document, must carry the folder's classification.
    wrong="$(sql "SELECT count(*) FROM opencg.entity
                  WHERE starts_with(source_uri, '$prefix') AND tombstoned_at IS NULL
                    AND classification <> '$want'")"
    [ "$wrong" -eq 0 ] || fail "$pack/$class: $wrong chunk(s) not classified $want"
  done
done

say "Split answers per persona"
TOKENS_DIR="$(mktemp -d)"
trap 'rm -rf "$TOKENS_DIR"' EXIT
for client in opencg-demo-reader opencg-demo-advisor opencg-demo-payments-ops opencg-demo-branch; do
  (umask 077 && printf 'authorization: Bearer %s\n' "$(client_token "$client")" >"$TOKENS_DIR/$client")
done

retrieve_as() { # CLIENT QUERY -> JSON
  python3 -c 'import json,sys; print(json.dumps({"correlation_id": sys.argv[2], "tool": "retrieve_for_context",
    "identity": {"principal": "demo-smoke", "roles": ["reader"], "tenant": "default"},
    "query": sys.argv[1], "top_k": 10, "token_budget": 4000}))' "$2" "demo-smoke-$1-$RANDOM" |
    curl -fsS -X POST "$PIPELINE_URL/retrieve" -H @"$TOKENS_DIR/$1" -H 'content-type: application/json' -d @-
}

for pack in "${PACKS[@]}"; do
  # Load the questions in this shell, so a missing, malformed or empty
  # questions.json fails the smoke instead of silently checking nothing.
  questions="$(python3 -c '
import json, sys
qs = json.load(open(sys.argv[1]))
if not qs:
    sys.exit(sys.argv[1] + " has no questions")
for q in qs:
    print(q["id"], q["persona"], q["question"], q["internal"], q["confidential"], sep="\t")
' "$DEMO/packs/$pack/questions.json")" || { fail "$pack: cannot read questions.json"; continue; }
  while IFS=$'\t' read -r id persona question internal confidential; do
    conf_uri="$(prefix_of "$pack" confidential)${confidential#confidential/}"
    int_uri="$(prefix_of "$pack" internal)${internal#internal/}"
    persona_json="$(retrieve_as "opencg-$persona" "$question")" || { fail "$id: retrieve as $persona failed"; continue; }
    reader_json="$(retrieve_as opencg-demo-reader "$question")" || { fail "$id: retrieve as demo-reader failed"; continue; }
    python3 - "$id" "$persona" "$conf_uri" "$int_uri" "$persona_json" "$reader_json" <<'PY' || failures=$((failures + 1))
import json, sys
qid, persona, conf, internal, persona_json, reader_json = sys.argv[1:]
p, r = json.loads(persona_json)["fragments"], json.loads(reader_json)["fragments"]
problems = []
if not any(f["source_uri"].startswith(conf) for f in p):
    problems.append(f"{persona} did not get {conf}")
# A leak is any fragment classified confidential, whatever its path.
leaked = [f["source_uri"] for f in r if f.get("classification", "").startswith("confidential")]
if leaked:
    problems.append(f"demo-reader got confidential fragment(s) {leaked[:2]}")
if not any(f["source_uri"].startswith(internal) for f in r):
    problems.append(f"demo-reader did not get the referral {internal}")
for msg in problems:
    print(f"✗ {qid}: {msg}", file=sys.stderr)
sys.exit(1 if problems else 0)
PY
  done <<<"$questions"
done

say "A bad PACK value stops seed and reset"
for script in seed reset; do
  if "$DEMO/scripts/$script.sh" payment >/dev/null 2>&1; then fail "$script.sh accepted PACK=payment"; fi
done

say "Reset, then re-seed: payments comes back, entities and concepts"
"$DEMO/scripts/reset.sh" all
"$DEMO/scripts/seed.sh" payments
in_payments="$(pack_uri_sql payments e.source_uri)"
live="$(sql "SELECT count(*) FROM opencg.entity e WHERE $in_payments AND e.tombstoned_at IS NULL")"
[ "$live" -gt 0 ] || fail "re-seed: no payments entities are live"
# Only concepts demo-reset tombstoned count; one a reviewer tombstoned stays so.
dead="$(sql "SELECT count(*) FROM opencg.concept c JOIN opencg.entity e ON e.entity_id = c.source_entity_id
             WHERE $in_payments AND c.state = 'tombstoned'
               AND (SELECT a.reason FROM opencg.graph_audit_log a WHERE a.target_kind = 'concept'
                    AND a.target_id = c.concept_id::text ORDER BY a.id DESC LIMIT 1) = '$DEMO_RESET_REASON'")"
[ "$dead" -eq 0 ] || fail "re-seed: $dead payments concept(s) still tombstoned after demo-reset"
"$DEMO/scripts/reset.sh" payments
[ "$failures" -eq 0 ] || die "demo smoke: $failures failure(s)"
echo "✓ demo smoke passed"
