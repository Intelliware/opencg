#!/bin/sh
# Apply infra/postgres/init/*.sql once each (add-helm-chart, design D8).
# Reads OPENCG__POSTGRES__URL. Prints one line per file: apply, skip or FAIL; never a value.
set -eu
DIR="${INIT_DIR:-/docker-entrypoint-initdb.d}"
sha() { (sha256sum "$1" 2>/dev/null || shasum -a 256 "$1") | cut -d' ' -f1; }
q() { psql "$OPENCG__POSTGRES__URL" -v ON_ERROR_STOP=1 -qAt "$@"; }

q -c "create schema if not exists opencg_meta; create table if not exists opencg_meta.schema_files (name text primary key, sha256 text not null, applied_at timestamptz not null default now());"
recorded="$(q -F ' ' -c "select name, sha256 from opencg_meta.schema_files")"

plan="$(mktemp)"
failed=0
for f in "$DIR"/*.sql; do
  name="$(basename "$f")"
  have="$(printf '%s\n' "$recorded" | awk -v n="$name" '$1 == n { print $2 }')"
  now="$(sha "$f")"
  if [ -z "$have" ]; then
    echo "apply $name"
    printf '%s\n' "$name $now $f" >> "$plan"
  elif [ "$have" = "$now" ]; then
    echo "skip $name"
  else
    echo "FAIL $name: recorded checksum differs; init files are append-only, add a new file instead"
    failed=1
  fi
done
[ "$failed" = 0 ] || exit 1

# One session holds an advisory lock; each file runs in its own transaction and is recorded in it.
{
  echo "select pg_advisory_lock(727274);"
  while read -r name now f; do
    echo "begin;"
    echo "\\i $f"
    echo "insert into opencg_meta.schema_files (name, sha256) values ('$name', '$now');"
    echo "commit;"
  done < "$plan"
} | q -f -
