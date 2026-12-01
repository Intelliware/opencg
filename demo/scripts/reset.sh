#!/usr/bin/env bash
# make demo-reset PACK=wealth|payments|retail|all
#
# Tombstones the pack's entities, and the concepts first seen in them, through the
# pipeline API as the opencg-demo-admin service account, so each tombstone is
# audited like any other. Re-running make demo-seed brings both back. The shared
# group documents are left alone, and so is any concept that a relationship found
# outside the pack also uses.
set -euo pipefail
# shellcheck source=demo/scripts/common.sh
source "$(cd "$(dirname "$0")" && pwd)/common.sh"

require_dev
select_packs "${1:-${PACK:-all}}"

TOKEN="$(client_token opencg-demo-admin)"
HEADER_FILE="$(mktemp)"
trap 'rm -f "$HEADER_FILE"' EXIT
(umask 077 && printf 'authorization: Bearer %s\n' "$TOKEN" >"$HEADER_FILE")

delete_all() {
  local kind="$1" path="$2" ids="$3" n=0 id
  for id in $ids; do
    curl -fsS -o /dev/null -X DELETE -H @"$HEADER_FILE" -H 'content-type: application/json' \
      -d "{\"reason\":\"$DEMO_RESET_REASON\"}" "$PIPELINE_URL/$path/$id" || die "DELETE /$path/$id failed"
    n=$((n + 1))
  done
  say "$n $kind tombstoned"
}

for pack in "${SELECTED[@]}"; do
  in_pack="$(pack_uri_sql "$pack" e.source_uri)"
  outside_pack="NOT $(pack_uri_sql "$pack" o.source_uri)"
  entities="$(sql "SELECT e.entity_id FROM opencg.entity e WHERE $in_pack AND e.tombstoned_at IS NULL")"
  concepts="$(sql "SELECT c.concept_id FROM opencg.concept c JOIN opencg.entity e ON e.entity_id = c.source_entity_id
                   WHERE $in_pack AND c.tombstoned_at IS NULL
                     AND NOT EXISTS (
                       SELECT 1 FROM opencg.relationship_edge r
                       JOIN opencg.relationship_evidence ev ON ev.edge_id = r.edge_id
                       JOIN opencg.entity o ON o.entity_id = ev.entity_id
                       WHERE (r.from_concept_id = c.concept_id OR r.to_concept_id = c.concept_id)
                         AND $outside_pack)")"
  say "$pack:"
  delete_all concepts graph/concepts "$concepts"
  delete_all entities entities "$entities"
done
echo "✓ demo reset: ${SELECTED[*]} (run make demo-seed to restore)"
