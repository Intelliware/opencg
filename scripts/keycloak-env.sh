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
#   scripts/keycloak-env.sh --move      one-time migration: cut the Keycloak
#                                       secrets out of `.env` into a new
#                                       `.env.keycloak` (see move_lines below)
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

SCRIPT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="${OPENCG_ROOT:-$SCRIPT_ROOT}"
ENV_FILE="$ROOT/.env"
KC_FILE="$ROOT/.env.keycloak"
KC_EXAMPLE="$ROOT/.env.keycloak.example"
BACKUP="$ROOT/.env.bak-keycloak-split"
DOCKER="${KEYCLOAK_ENV_DOCKER:-docker}"
MIGRATION='docs/OPERATIONS.md, section "Moving Keycloak secrets to .env.keycloak"'
MIN_COMPOSE="2.17.0"

die() {
	echo "✗ keycloak-env: $*"
	exit 1
}
say() { echo "keycloak-env: $*"; }
inline() { printf '%s' "$1" | tr '\n' ' ' | sed 's/ *$//'; }

# _kenv_split FILE NAMES MOVED KEPT: copy each line of FILE, byte for byte and in
# order, to MOVED if it is an active assignment (the rule in _kenv_parse) of one
# of NAMES (one per line), otherwise to KEPT. Comment lines stay in KEPT.
_kenv_split() {
	LC_ALL=C awk -v names="$(inline "$2")" -v moved="$3" -v kept="$4" '
	BEGIN { n = split(names, list, " "); for (i = 1; i <= n; i++) want[list[i]] = 1 }
	{
		line = $0
		sub(/\r$/, "", line)
		name = ""
		if (line !~ /^[ \t]*(#|$)/) {
			sub(/^[ \t]+/, "", line)
			if (line ~ /^export[ \t]+/) sub(/^export[ \t]+/, "", line)
			eq = index(line, "=")
			if (eq > 0) { name = substr(line, 1, eq - 1); sub(/[ \t]+$/, "", name) }
		}
		if (name != "" && (name in want)) print > moved
		else print > kept
	}' "$1" && touch "$3" "$4"
}

TMPS=()
cleanup_tmps() { [ "${#TMPS[@]}" -eq 0 ] || rm -f "${TMPS[@]}"; }
# newtmp VAR: a new mode-600 file next to the backup (gitignored by `.env.bak*`,
# so a file left by a killed run is never committed), removed on exit.
newtmp() {
	local t
	t="$(mktemp "$BACKUP.tmp-XXXXXX" 2>/dev/null)" ||
		die "could not create a temporary file in $ROOT. Nothing was changed."
	TMPS+=("$t")
	printf -v "$1" '%s' "$t"
}

# --move (design D8): cut the active assignments of the moved names out of .env
# into a new .env.keycloak (mode 600), word for word and in order, after backing
# up .env to .env.bak-keycloak-split with its permissions. Prints names only.
# Safe to re-run: done, it says there is nothing to move; interrupted after
# .env.keycloak was written, it finishes; every refusal changes nothing.
move_lines() {
	local example="$KC_EXAMPLE" names target moved_tmp kept_tmp bak_tmp kc_tmp env_tmp
	local moved_names missing left resume=0
	if [ -L "$ENV_FILE" ]; then
		target="$(readlink "$ENV_FILE")"
		case "$target" in /*) ;; *) target="$ROOT/$target" ;; esac
		target="$(cd "$(dirname "$target")" && pwd -P)/$(basename "$target")"
		die "$ENV_FILE is a symlink to $target. Run --move against the checkout that holds the file, so .env.keycloak sits next to it: OPENCG_ROOT=$(dirname "$target") scripts/keycloak-env.sh --move. Nothing was changed."
	fi
	# A checkout older than this change has no example; the names come from the
	# script's own checkout then.
	[ -f "$example" ] || example="$SCRIPT_ROOT/.env.keycloak.example"
	[ -f "$example" ] || die "no .env.keycloak.example in $ROOT or next to this script. Nothing was changed."
	names="$(kenv_names "$example")"
	[ -n "$names" ] || die "$example assigns no variables. Nothing was changed."
	[ -r "$ENV_FILE" ] || die "$ENV_FILE is not readable. Nothing was changed."
	[ -w "$ROOT" ] || die "$ROOT is not writable, so .env.keycloak and the backup can't be created there. Nothing was changed."
	# A checkout older than this change doesn't ignore .env.keycloak: a secrets file
	# that `git add -A` would pick up is never created.
	if git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		local f
		for f in .env.keycloak .env.bak-keycloak-split; do
			git -C "$ROOT" check-ignore -q "$f" 2>/dev/null ||
				die "git in $ROOT does not ignore $f, so it could be committed. Add a \`$f\` line to .gitignore, or to the repository's .git/info/exclude (it applies to every worktree), then run --move again. Nothing was changed."
		done
	fi
	trap cleanup_tmps EXIT

	newtmp moved_tmp
	newtmp kept_tmp
	_kenv_split "$ENV_FILE" "$names" "$moved_tmp" "$kept_tmp" ||
		die "could not read $ENV_FILE. Nothing was changed."
	if [ ! -s "$moved_tmp" ]; then
		if [ -e "$KC_FILE" ]; then
			say "nothing to move: .env assigns none of the Keycloak secrets, and .env.keycloak exists."
		else
			say "nothing to move: .env assigns none of the Keycloak secrets. With the bundled Keycloak in dev or test, \`make up-d\` creates .env.keycloak from .env.keycloak.example; otherwise copy the example and set real values."
		fi
		return 0
	fi
	moved_names="$(kenv_names "$moved_tmp")"

	# An existing .env.keycloak is only accepted when it holds exactly these lines,
	# which means an earlier --move stopped before rewriting .env.
	if [ -e "$KC_FILE" ] || [ -L "$KC_FILE" ]; then
		if [ -f "$KC_FILE" ] && cmp -s "$moved_tmp" "$KC_FILE"; then
			resume=1
		else
			die ".env.keycloak already exists, and .env still assigns $(inline "$moved_names"). Merge them by hand: keep one line per name in .env.keycloak, delete them from .env, then run \`scripts/keycloak-env.sh\` to check. See $MIGRATION. Nothing was changed."
		fi
	fi

	if [ -e "$BACKUP" ] || [ -L "$BACKUP" ]; then
		cmp -s "$ENV_FILE" "$BACKUP" ||
			die "$BACKUP already exists and differs from .env, so it may be the only copy of an older .env. Move it aside, then run --move again. Nothing was changed."
	else
		newtmp bak_tmp
		{ cp -p "$ENV_FILE" "$bak_tmp" && mv -f "$bak_tmp" "$BACKUP"; } 2>/dev/null ||
			die "could not back up .env to $BACKUP. Nothing was changed."
		cmp -s "$ENV_FILE" "$BACKUP" || die "the backup $BACKUP does not match .env. .env is unchanged."
	fi

	if [ "$resume" = 0 ]; then
		newtmp kc_tmp
		{ cat "$moved_tmp" >"$kc_tmp" && chmod 600 "$kc_tmp" && mv -f "$kc_tmp" "$KC_FILE"; } 2>/dev/null ||
			die "could not create $KC_FILE. .env is unchanged; its backup is $BACKUP."
	fi
	chmod 600 "$KC_FILE" 2>/dev/null || die "could not set $KC_FILE to mode 600."

	# Same inode semantics as an editor's save: a copy with .env's permissions,
	# the kept lines, then an atomic rename over .env.
	newtmp env_tmp
	{ cp -p "$ENV_FILE" "$env_tmp" && cat "$kept_tmp" >"$env_tmp" && mv -f "$env_tmp" "$ENV_FILE"; } 2>/dev/null ||
		die "could not rewrite $ENV_FILE. .env.keycloak holds the moved lines and $BACKUP the previous .env; run --move again to finish."

	left="$(LC_ALL=C comm -12 <(kenv_names "$ENV_FILE") <(printf '%s\n' "$names"))"
	[ -z "$left" ] || die "$(inline "$left") still assigned in .env after the move; restore it from $BACKUP and report this."

	say "moved to .env.keycloak (mode 600): $(inline "$moved_names")"
	say "removed those lines from .env. The previous .env is $BACKUP, with the same permissions (gitignored); delete it once the stack runs."
	missing="$(LC_ALL=C comm -13 <(printf '%s\n' "$moved_names") <(printf '%s\n' "$names"))"
	if [ -n "$missing" ]; then
		say "not in .env, so not moved: $(inline "$missing"). In dev or test, copy those lines from .env.keycloak.example if you use the bundled Keycloak; in staging or production, leave the smoke, dev-user and demo lines out."
	fi
}

mode=""
case "${1:-}" in
"") ;;
--keycloak) mode=keycloak ;;
--move) mode=move ;;
*) die "usage: scripts/keycloak-env.sh [--keycloak | --move]" ;;
esac
keycloak=0
[ "$mode" != keycloak ] || keycloak=1

# 1. .env
[ -f "$ENV_FILE" ] || die "$ENV_FILE not found. Run \`cp .env.example .env\` first."
if [ "$mode" = move ]; then
	move_lines
	exit 0
fi
[ -f "$KC_EXAMPLE" ] || die "$KC_EXAMPLE not found; this checkout predates the Keycloak env file."

moved="$(kenv_names "$KC_EXAMPLE")"
[ -n "$moved" ] || die "$KC_EXAMPLE assigns no variables"

# 2. Leftover Keycloak secrets in .env (names only).
leftover="$(LC_ALL=C comm -12 <(kenv_names "$ENV_FILE") <(printf '%s\n' "$moved"))"
if [ -n "$leftover" ]; then
	die "$(printf '%s' "$leftover" | tr '\n' ' ') still assigned in .env. These Keycloak secrets now live in .env.keycloak, because compose loads .env into every openCG service. Without the bundled Keycloak, delete these lines from .env; with it, move them to .env.keycloak, keeping their values (\`scripts/keycloak-env.sh --move\` does that). See $MIGRATION."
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
