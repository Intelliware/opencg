#!/usr/bin/env bash
# Preflight for the bundled Keycloak's secrets (split-keycloak-env, design D4-D6).
#
# The bundled Keycloak's secrets live in `.env.keycloak` (template:
# `.env.keycloak.example`), never in `.env`: compose loads `.env` into every
# openCG service, so a secret there reaches containers that never use it.
#
#   scripts/keycloak-env.sh             before starting the stack WITHOUT the
#                                       bundled Keycloak: steps 1-2 only
#   scripts/keycloak-env.sh --keycloak  before starting the bundled Keycloak
#                                       (or `make db-apply SQL=015_keycloak_db.sh`):
#                                       steps 1-4
#
#   1. `.env` must exist.
#   2. `.env` must not assign any variable named in `.env.keycloak.example`
#      (names are printed, never values).
#   3. --keycloak and no `.env.keycloak`: copy the example in dev/test, stop
#      otherwise.
#   4. --keycloak: give Postgres the Keycloak database password (recreating the
#      container once if it lacks it; the data volume is kept) and run
#      infra/postgres/init/015_keycloak_db.sh, which creates Keycloak's role and
#      database if they are missing.
#   With `.env.keycloak` present it also refuses Compose older than v2.17.0,
#   which silently uses only the last of several --env-file flags.
#
# Everything it prints goes to stderr: callers such as demo/scripts/smoke.sh and
# tests/smoke/fixture.sh keep stdout for data.
#
# Sourced (`source scripts/keycloak-env.sh`), it only defines the env-file
# helpers kenv_get and kenv_names, used by tests/smoke/lib.sh and
# demo/scripts/common.sh to read `.env.keycloak` the way Compose does.
#
# Environment: OPENCG_ROOT (default: this checkout), KEYCLOAK_ENV_DOCKER (the
# docker command; tests point it at a stub).

# --- env-file parsing ---------------------------------------------------------
# Compose's rules (phase 0b, design.md): `export ` prefix, whitespace around the
# name and `=`, `#` comment lines, a trailing CR, one layer of "..." (with \" and
# \\ unescaped) or '...' quotes, an inline ` #` comment after an unquoted value,
# surrounding whitespace on an unquoted value trimmed; the last assignment wins.
# Prints NAME<TAB>VALUE for every active assignment, in file order.
_kenv_parse() {
	LC_ALL=C awk '
	{
		line = $0
		sub(/\r$/, "", line)
		if (line ~ /^[ \t]*(#|$)/) next
		sub(/^[ \t]+/, "", line)
		if (line ~ /^export[ \t]+/) sub(/^export[ \t]+/, "", line)
		eq = index(line, "=")
		if (eq == 0) next
		name = substr(line, 1, eq - 1)
		sub(/[ \t]+$/, "", name)
		if (name !~ /^[A-Za-z_][A-Za-z0-9_.]*$/) next
		v = substr(line, eq + 1)
		sub(/^[ \t]+/, "", v)
		q = substr(v, 1, 1)
		if (q == "\"") {
			out = ""; i = 2
			while (i <= length(v)) {
				c = substr(v, i, 1)
				if (c == "\\" && i < length(v)) {
					n = substr(v, i + 1, 1)
					if (n == "\"" || n == "\\") { out = out n; i += 2; continue }
				}
				if (c == "\"") break
				out = out c; i++
			}
			v = out
		} else if (q == "'\''") {
			rest = substr(v, 2)
			end = index(rest, "'\''")
			v = (end > 0) ? substr(rest, 1, end - 1) : rest
		} else {
			if (match(v, /[ \t]#/)) v = substr(v, 1, RSTART - 1)
			sub(/[ \t]+$/, "", v)
		}
		printf "%s\t%s\n", name, v
	}' "$1"
}

# kenv_get FILE NAME: print NAME's value (last assignment wins); status 1 if FILE
# is missing or does not assign NAME.
kenv_get() {
	[ -f "$1" ] || return 1
	_kenv_parse "$1" | LC_ALL=C awk -F '\t' -v n="$2" '
		$1 == n { v = substr($0, length(n) + 2); found = 1 }
		END { if (!found) exit 1; printf "%s", v }'
}

# kenv_names FILE: print the names FILE assigns, one per line, sorted, unique.
kenv_names() {
	[ -f "$1" ] || return 0
	_kenv_parse "$1" | cut -f1 | LC_ALL=C sort -u
}

# Sourced: only the helpers above.
if [ "${BASH_SOURCE[0]}" != "$0" ]; then
	return 0
fi

# --- preflight ----------------------------------------------------------------
set -euo pipefail
exec >&2

ROOT="${OPENCG_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
ENV_FILE="$ROOT/.env"
KC_FILE="$ROOT/.env.keycloak"
KC_EXAMPLE="$ROOT/.env.keycloak.example"
DOCKER="${KEYCLOAK_ENV_DOCKER:-docker}"
MIGRATION='docs/OPERATIONS.md, section "Moving Keycloak secrets to .env.keycloak"'
MIN_COMPOSE="2.17.0"

die() {
	echo "✗ keycloak-env: $*"
	exit 1
}
say() { echo "keycloak-env: $*"; }

keycloak=0
case "${1:-}" in
"") ;;
--keycloak) keycloak=1 ;;
*) die "usage: scripts/keycloak-env.sh [--keycloak]" ;;
esac

# 1. .env
[ -f "$ENV_FILE" ] || die "$ENV_FILE not found. Run \`cp .env.example .env\` first."
[ -f "$KC_EXAMPLE" ] || die "$KC_EXAMPLE not found; this checkout predates the Keycloak env file."

moved="$(kenv_names "$KC_EXAMPLE")"
[ -n "$moved" ] || die "$KC_EXAMPLE assigns no variables"

# 2. Leftover Keycloak secrets in .env (names only).
leftover="$(LC_ALL=C comm -12 <(kenv_names "$ENV_FILE") <(printf '%s\n' "$moved"))"
if [ -n "$leftover" ]; then
	die "$(printf '%s' "$leftover" | tr '\n' ' ') still assigned in .env. These Keycloak secrets now live in .env.keycloak, because compose loads .env into every openCG service. Without the bundled Keycloak, delete these lines from .env; with it, move them to .env.keycloak, keeping their values. See $MIGRATION."
fi

# The environment the stack runs as: the shell wins over .env; unset means production.
if [ -n "${OPENCG__ENVIRONMENT+set}" ]; then
	environment="$OPENCG__ENVIRONMENT"
else
	environment="$(kenv_get "$ENV_FILE" OPENCG__ENVIRONMENT || true)"
fi
environment="${environment:-production}"

# 3. A missing .env.keycloak when the bundled Keycloak is about to start.
if [ "$keycloak" = 1 ] && [ ! -f "$KC_FILE" ]; then
	case "$environment" in
	dev | test)
		(umask 077 && cp "$KC_EXAMPLE" "$KC_FILE")
		say "created .env.keycloak from .env.keycloak.example (OPENCG__ENVIRONMENT=$environment; public dev-only values)."
		;;
	*)
		die ".env.keycloak not found, and the bundled Keycloak needs it. Copy .env.keycloak.example to .env.keycloak and set real secrets (OPENCG__ENVIRONMENT=$environment). See $MIGRATION."
		;;
	esac
fi

# Two --env-file flags need Compose v2.17.0+: older versions silently use only the last.
if [ -f "$KC_FILE" ]; then
	version="$("$DOCKER" compose version --short 2>/dev/null || true)"
	version="${version#v}"
	if [ -n "$version" ] &&
		[ "$(printf '%s\n%s\n' "$MIN_COMPOSE" "$version" | LC_ALL=C sort -t. -k1,1n -k2,2n -k3,3n | head -n1)" != "$MIN_COMPOSE" ]; then
		die "Docker Compose $version is too old: .env.keycloak needs v$MIN_COMPOSE or later, because older versions silently ignore all but the last --env-file. Upgrade Docker Compose."
	fi
fi

[ "$keycloak" = 1 ] || exit 0

# 4. Keycloak's database. Resolve the password as Compose does: a set shell
# variable wins, even when empty; otherwise the last assignment in .env.keycloak.
if [ -n "${OPENCG__KEYCLOAK__DB_PASSWORD+set}" ]; then
	db_password="$OPENCG__KEYCLOAK__DB_PASSWORD"
else
	db_password="$(kenv_get "$KC_FILE" OPENCG__KEYCLOAK__DB_PASSWORD || true)"
fi
[ -n "$db_password" ] ||
	die "OPENCG__KEYCLOAK__DB_PASSWORD is empty (shell or .env.keycloak). Set it as in .env.keycloak.example."
unset db_password

compose=("$DOCKER" compose -f "$ROOT/infra/compose/docker-compose.yml"
	--env-file "$ENV_FILE" --env-file "$KC_FILE" --profile dev)

# A bare compose key that is unset shows up in `docker inspect` as NAME with no
# `=` (Docker's "unset"), so only NAME= counts. Names are kept, values dropped.
pg_id="$("${compose[@]}" ps -q postgres 2>/dev/null || true)"
if [ -n "$pg_id" ]; then
	pg_names="$("$DOCKER" inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$pg_id" 2>/dev/null |
		sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' || true)"
	case $'\n'"$pg_names"$'\n' in
	*$'\n'OPENCG__KEYCLOAK__DB_PASSWORD$'\n'*) ;;
	*) say "recreating Postgres once so it gets the Keycloak database password; its data volume is kept." ;;
	esac
fi
"${compose[@]}" up -d --wait postgres
"${compose[@]}" exec -T postgres bash -s <"$ROOT/infra/postgres/init/015_keycloak_db.sh"
