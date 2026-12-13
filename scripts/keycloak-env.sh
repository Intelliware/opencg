#!/usr/bin/env bash
# Preflight for the bundled Keycloak's secrets (split-keycloak-env, design D4-D6).
#
# The bundled Keycloak's secrets live in `.env.keycloak` (template:
# `.env.keycloak.example`), never in `.env`, which holds openCG's own settings.
# Compose substitutes `.env.keycloak` only into Keycloak and (the database
# password) Postgres; no openCG service receives any of it.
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
#   1. `.env` must exist, and Compose must be able to read it (a line Compose
#      can't parse is named, never printed: Compose's own error can show it).
#   2. `.env` must not assign any variable named in `.env.keycloak.example`
#      (names are printed, never values).
#   3. --keycloak and no `.env.keycloak`: copy the example in dev/test, stop
#      otherwise.
#   4. --keycloak: refuse an empty database password, and a dev-only- one
#      outside dev/test; give Postgres the password (recreating the container
#      once if it lacks it; the data volume is kept), wait until it accepts TCP
#      connections and run infra/postgres/init/015_keycloak_db.sh, which creates
#      Keycloak's role and database if they are missing.
#   With `.env.keycloak` present it also checks that Compose can read it, and
#   refuses Compose older than v2.17.0, which silently uses only the last of
#   several --env-file flags.
#
# Everything it prints goes to stderr: callers such as demo/scripts/smoke.sh and
# tests/smoke/fixture.sh keep stdout for data.
#
# Sourced (`source scripts/keycloak-env.sh`), it only defines the env-file
# helpers (kenv_get, kenv_get_after, kenv_names, kenv_check), used by the
# Makefile, tests/smoke/lib.sh and demo/scripts/common.sh to read `.env` and
# `.env.keycloak` the way Compose does.
#
# Environment: OPENCG_ROOT (default: this checkout), KEYCLOAK_ENV_DOCKER (the
# docker command; tests point it at a stub), KEYCLOAK_ENV_PG_WAIT (seconds to
# wait for Postgres to accept TCP connections, default 60).

# --- env-file parsing ---------------------------------------------------------
# One parser for Compose's env-file rules, tested against values Docker Compose
# itself resolved (scripts/tests/fixtures/compose-env-cases.json; the e2e suite's
# services/admin-ui/e2e/dotenv.ts is a copy tested against the same file):
#   - `NAME=value` or `NAME: value`, an optional `export `, whitespace around the
#     name and the separator, `#` comment lines, a trailing CR, a UTF-8 byte
#     order mark before the first line; the last assignment wins;
#   - a bare `NAME` takes the value NAME already has (shell first, then earlier
#     assignments), and assigns nothing if it has none;
#   - unquoted: an inline comment starting at a space followed by `#` (not a
#     tab) and trailing whitespace are dropped;
#   - "...": \" \\ \n \t \r \a \b \f \v \$ and \0NNN (octal) are unescaped
#     (others kept; \0 before anything but three octal digits drops the 0), and
#     the value may span lines;
#   - '...': only \' is unescaped, nothing is interpolated, and it may span lines;
#   - unquoted and "..." values are interpolated: $$ is a `$`; $NAME, ${NAME},
#     ${NAME:-w}, ${NAME-w}, ${NAME:+w}, ${NAME+w} (nested), ${NAME:?w} and
#     ${NAME?w}, looking up the shell first, then earlier assignments in this and
#     earlier files;
#   - unterminated quotes or templates, a missing required variable, a name with
#     a space and a name with ASCII punctuation other than `_ . - [ ]` are errors.
# Files are passed in KENV_FILES (one per line; the last is read, the earlier
# ones only feed interpolation), never as awk operands, so a path with `=` is safe.
# Modes: get (print WANT's value), names, check, dump ("NAME<TAB>VALUE" per name,
# with \001 doubled and newline and tab written as \001n and \001t), and split
# (KENV_MOVED and KENV_KEPT, see _kenv_split).
_kenv_run() { # MODE WANT FILE...
	local mode="$1" want="$2" files
	shift 2
	files="$(printf '%s\n' "$@")"
	KENV_FILES="$files" KENV_MODE="$mode" KENV_WANT="$want" LC_ALL=C awk '
	function lookup(n) {
		if (n in ENVIRON) { known = 1; return ENVIRON[n] }
		if (n in isset) { known = 1; return vars[n] }
		known = 0
		return ""
	}
	function interp(s,    out, i, n, c, j, depth, inner, name, rest, op, word, val, def) {
		out = ""; i = 1; n = length(s)
		while (i <= n) {
			c = substr(s, i, 1)
			if (c != "$" || i == n) { out = out c; i++; continue }
			if (substr(s, i + 1, 1) == "{") {
				depth = 1
				for (j = i + 2; j <= n; j++) {
					if (substr(s, j, 2) == "${") { depth++; j++; continue }
					if (substr(s, j, 1) == "}" && --depth == 0) break
				}
				if (depth > 0) { err = "an unterminated ${...}"; return "" }
				inner = substr(s, i + 2, j - i - 2)
				if (!match(inner, /^[A-Za-z_][A-Za-z0-9_]*/)) { err = "an invalid ${...}"; return "" }
				name = substr(inner, 1, RLENGTH); rest = substr(inner, RLENGTH + 1)
				val = lookup(name); def = known
				if (rest == "") out = out val
				else {
					op = substr(rest, 1, 1) == ":" ? substr(rest, 1, 2) : substr(rest, 1, 1)
					word = substr(rest, length(op) + 1)
					if (op == ":-") out = out ((def && val != "") ? val : interp(word))
					else if (op == "-") out = out (def ? val : interp(word))
					else if (op == ":+") out = out ((def && val != "") ? interp(word) : "")
					else if (op == "+") out = out (def ? interp(word) : "")
					else if (op == ":?" || op == "?") {
						if (!def || (op == ":?" && val == "")) { err = "a required variable that is not set"; return "" }
						out = out val
					} else { err = "an invalid ${...}"; return "" }
				}
				if (err != "") return ""
				i = j + 1
				continue
			}
			if (match(substr(s, i + 1), /^[A-Za-z_][A-Za-z0-9_]*/)) {
				out = out lookup(substr(s, i + 1, RLENGTH)); i += 1 + RLENGTH
				continue
			}
			out = out "$"; i++
		}
		return out
	}
	function fail(line, name, kind) {
		if (mode == "check") printf "%d\t%s\t%s\n", line, name, kind
		exit 3
	}
	# 0: a name; 1: not one, skipped (non-ASCII, which Compose accepts as a
	# letter); fails on a space or ASCII punctuation, which Compose rejects.
	function badname(s, line,    x) {
		if (s ~ /[ \t]/) fail(line, "", "a name with a space")
		if (s ~ /^[A-Za-z0-9_.\[\]-]+$/) return 0
		for (x = 1; x <= length(s); x++)
			if (index("!\"#$%&\047()*+,/;<>?@\\^`{|}~", substr(s, x, 1))) fail(line, "", "an invalid name")
		return 1
	}
	function oct(d) { return substr(d, 1, 1) * 64 + substr(d, 2, 1) * 8 + substr(d, 3, 1) }
	function enc(s) {
		gsub(/\001/, "\001\001", s); gsub(/\n/, "\001n", s); gsub(/\t/, "\001t", s)
		return s
	}
	function assign(name, value) {
		vars[name] = value; isset[name] = 1
		if (f == nf) got[name] = value
	}
	function own(name, from, to,    x) {
		if (f != nf) return
		for (x = from; x <= to; x++) owner[x] = name
		if (!(name in listed)) { listed[name] = 1; order[++count] = name }
		if (to > from && !multi) { multi = 1; multiname = name; multiline = from }
	}
	BEGIN {
		nf = split(ENVIRON["KENV_FILES"], files, "\n")
		mode = ENVIRON["KENV_MODE"]; want = ENVIRON["KENV_WANT"]
		trail = "[ \t\r\013\014]+$"
		for (f = 1; f <= nf; f++) {
			n = 0
			while ((r = (getline raw < files[f])) > 0) L[++n] = raw
			if (r < 0) { if (f == nf) exit 1; continue }
			close(files[f])
			k = 1
			while (k <= n) {
				start = k; line = L[k++]; sub(/\r$/, "", line)
				if (start == 1 && substr(line, 1, 3) == "\357\273\277") line = substr(line, 4)
				if (line ~ /^[ \t]*(#|$)/) continue
				sub(/^[ \t]+/, "", line)
				if (line ~ /^export[ \t]+/) sub(/^export[ \t]+/, "", line)
				e = index(line, "="); c = index(line, ":")
				sep = (e && (!c || e < c)) ? e : c
				if (!sep) {
					sub(/[ \t]+$/, "", line)
					if (badname(line, start)) continue
					val = lookup(line)
					if (known) assign(line, val)
					own(line, start, start)
					continue
				}
				name = substr(line, 1, sep - 1); sub(/[ \t]+$/, "", name)
				if (badname(name, start)) continue
				v = substr(line, sep + 1); sub(/^[ \t]+/, "", v)
				q = substr(v, 1, 1); err = ""
				if (q == "\"" || q == "\047") {
					body = substr(v, 2); out = ""; closed = 0
					while (1) {
						m = length(body)
						for (i = 1; i <= m; i++) {
							ch = substr(body, i, 1)
							if (ch == "\\" && i < m) {
								nx = substr(body, ++i, 1)
								if (q == "\047") out = out (nx == "\047" ? "\047" : "\\" nx)
								else if (nx == "n") out = out "\n"
								else if (nx == "t") out = out "\t"
								else if (nx == "r") out = out "\r"
								else if (nx == "a") out = out "\007"
								else if (nx == "b") out = out "\010"
								else if (nx == "f") out = out "\014"
								else if (nx == "v") out = out "\013"
								else if (nx == "\"" || nx == "\\") out = out nx
								else if (nx == "$") out = out "\001"
								else if (nx == "0") {
									d = substr(body, i + 1, 3); sub(/[^0-9].*$/, "", d); i += length(d)
									if (d ~ /^[0-7][0-7][0-7]$/ && oct(d) > 0 && oct(d) < 256) out = out sprintf("%c", oct(d))
									else out = out "\\" d
								}
								else out = out "\\" nx
								continue
							}
							if (ch == q) { closed = 1; break }
							if (q == "\"" && ch == "$" && substr(body, i + 1, 1) == "$") { out = out "\001"; i++; continue }
							out = out ch
						}
						if (closed) break
						if (k > n) fail(start, name, "a quoted value that is never closed")
						out = out "\n"; body = L[k++]; sub(/\r$/, "", body)
					}
					value = (q == "\"") ? interp(out) : out
				} else {
					if (match(v, / #/)) v = substr(v, 1, RSTART - 1)
					sub(trail, "", v)
					gsub(/\$\$/, "\001", v)
					value = interp(v)
				}
				if (err != "") fail(start, name, err)
				gsub(/\001/, "$", value)
				assign(name, value)
				own(name, start, k - 1)
			}
		}
		if (mode == "get") { if (!(want in got)) exit 1; printf "%s", got[want]; exit 0 }
		if (mode == "names") for (x = 1; x <= count; x++) print order[x]
		if (mode == "dump") for (x = 1; x <= count; x++) if (order[x] in got) printf "%s\t%s\n", order[x], enc(got[order[x]])
		if (mode == "split") {
			if (multi) { printf "%s %d\n", multiname, multiline; exit 4 }
			nw = split(want, wl, " ")
			for (x = 1; x <= nw; x++) wanted[wl[x]] = 1
			moved = ENVIRON["KENV_MOVED"]; kept = ENVIRON["KENV_KEPT"]
			printf "" > moved; printf "" > kept
			for (x = 1; x <= n; x++) {
				eol = (x < n || ENVIRON["KENV_NOEOL"] != "1") ? "\n" : ""
				dest = ((x in owner) && (owner[x] in wanted)) ? moved : kept
				printf "%s%s", L[x], eol > dest
			}
			if (close(moved) != 0 || close(kept) != 0) exit 2
		}
		exit 0
	}'
}

# kenv_get FILE NAME: print NAME's value in FILE (last assignment wins); status 1
# if FILE is missing or doesn't assign NAME, 3 if it can't be parsed.
kenv_get() {
	[ -f "$1" ] || return 1
	_kenv_run get "$2" "$1"
}

# kenv_get_after EARLIER FILE NAME: the same, with EARLIER's assignments visible
# to FILE's interpolation, as when Compose reads `--env-file EARLIER --env-file FILE`.
kenv_get_after() {
	[ -f "$2" ] || return 1
	_kenv_run get "$3" "$1" "$2"
}

# kenv_names FILE: print the names FILE assigns, one per line, sorted, unique.
kenv_names() {
	[ -f "$1" ] || return 0
	{ _kenv_run names "" "$1" || true; } | LC_ALL=C sort -u
}

# kenv_check FILE [EARLIER]: status 0 if Compose can read FILE; otherwise print
# "LINE<TAB>NAME<TAB>PROBLEM" for the first problem (never a value), status 3.
kenv_check() {
	[ -f "$1" ] || return 0
	if [ -n "${2:-}" ] && [ -f "$2" ]; then _kenv_run check "" "$2" "$1"; else _kenv_run check "" "$1"; fi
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
# syntax_problem LABEL OUT: "line N of LABEL (NAME) has PROBLEM" from kenv_check's
# OUT (split by hand: `read` would merge the tabs around an empty name).
syntax_problem() {
	local line="${2%%$'\t'*}" rest="${2#*$'\t'}" name problem
	name="${rest%%$'\t'*}"
	problem="${rest#*$'\t'}"
	printf 'line %s of %s%s has %s' "${line:-?}" "$1" "${name:+ ($name)}" "${problem:-a problem}"
}

# --- --move (design D8) ---------------------------------------------------------

# _kenv_split FILE NAMES: copy each line of FILE, byte for byte and in order, to
# the file $KENV_MOVED if it belongs to an assignment (as the parser above reads
# it, bare `NAME` lines included) of one of NAMES (one per line), otherwise to
# $KENV_KEPT; a missing final newline stays missing. Exits 3 if Compose couldn't
# read FILE, 4, printing "NAME LINE", at an assignment whose quoted value spans
# lines, and 2 if an output can't be written.
_kenv_split() {
	local noeol=0
	[ ! -s "$1" ] || [ -z "$(tail -c 1 "$1")" ] || noeol=1
	KENV_NOEOL="$noeol" _kenv_run split "$(inline "$2")" "$1"
}

# _kenv_dump [EARLIER] FILE: "NAME<TAB>VALUE" for each variable FILE assigns,
# sorted, values encoded on one line (see _kenv_run). Holds secrets: keep it in a
# variable, never print it.
_kenv_dump() { _kenv_run dump "" "$@" | LC_ALL=C sort; }

TMPS=()
MOVE_CREATED=() # .env.keycloak and backup, if this run created them
MOVE_DONE=0     # set once .env has been replaced
MOVE_NAMES=""   # the names --move moves, and the files rollback_move compares
MOVED_TMP=""
CHK_MOVED=""
CHK_KEPT=""
LOCK="$BACKUP.lock"
TAKEOVER="$LOCK.takeover"
LOCKED=0
TAKING=0
cleanup_tmps() {
	[ "${#TMPS[@]}" -eq 0 ] || rm -f -- "${TMPS[@]}"
	[ "$LOCKED" = 0 ] || ! lock_is_ours || rm -f -- "$LOCK"
	[ "$TAKING" = 0 ] || rmdir -- "$TAKEOVER" 2>/dev/null || true
	LOCKED=0 TAKING=0
}
lock_is_ours() { [ -L "$LOCK" ] && [ "$(readlink "$LOCK" 2>/dev/null)" = "$$" ]; }
# make_lock: create $LOCK as a symlink to this process's ID, only if nothing is
# there. `ln -s` would create the link inside a directory, so one is refused and
# the result checked.
make_lock() {
	if [ -d "$LOCK" ] && [ ! -L "$LOCK" ]; then return 1; fi
	ln -sn "$$" "$LOCK" 2>/dev/null || return 1
	lock_is_ours && return 0
	[ ! -L "$LOCK/$$" ] || rm -f -- "$LOCK/$$"
	return 1
}
# process_alive PID: kill -0 fails with EPERM for another user's live process.
process_alive() {
	local out
	out="$(LC_ALL=C kill -0 "$1" 2>&1)" && return 0
	case "$out" in *"not permitted"*) return 0 ;; esac
	return 1
}
# take_lock: a symlink whose target is this process's ID, created atomically
# (gitignored by `.env.bak*`). A lock whose process is gone is taken over by the
# one run that creates the directory $TAKEOVER, and only while the lock still
# names that process, so two runs can't both take it.
take_lock() {
	local pid
	if { [ -e "$LOCK" ] || [ -L "$LOCK" ]; } && [ ! -L "$LOCK" ]; then
		die "$LOCK is not a lock that --move made (it isn't a symlink). Move it aside, then run --move again. Nothing was changed."
	fi
	if make_lock; then LOCKED=1; return 0; fi
	pid="$(readlink "$LOCK" 2>/dev/null || true)"
	case "$pid" in
	"" | *[!0-9]*) die "$LOCK is not a lock that --move made (its target isn't a process ID). If no --move is running, delete it, then run --move again. Nothing was changed." ;;
	esac
	if process_alive "$pid"; then
		die "another --move (process $pid) is running in $ROOT. Wait for it; if none is running, delete $LOCK. Then run --move again. Nothing was changed."
	fi
	mkdir -- "$TAKEOVER" 2>/dev/null ||
		die "another --move is taking over the stale lock $LOCK. Wait for it; if none is running, delete the directory $TAKEOVER. Then run --move again. Nothing was changed."
	TAKING=1
	[ "$(readlink "$LOCK" 2>/dev/null || true)" != "$pid" ] || rm -f -- "$LOCK"
	make_lock || die "could not take the lock $LOCK: another --move took it first. Nothing was changed."
	LOCKED=1
	rmdir -- "$TAKEOVER" 2>/dev/null || true
	TAKING=0
}
# remove_leftovers: temporary files (copies of .env) that a run killed with
# SIGKILL left behind; never this run's own.
remove_leftovers() {
	local old own n=0
	for old in "$BACKUP".tmp-*; do
		[ -e "$old" ] || [ -L "$old" ] || continue
		for own in "${TMPS[@]}"; do [ "$old" != "$own" ] || continue 2; done
		if rm -f -- "$old" 2>/dev/null && [ ! -e "$old" ]; then
			n=$((n + 1))
		else
			say "could not remove $old, a temporary copy of .env left by an interrupted --move; delete it by hand."
		fi
	done
	[ "$n" = 0 ] || say "removed $n temporary file(s) left by an interrupted --move."
}
# env_holds_moved: .env, as it is now, still holds exactly the lines this run moved.
env_holds_moved() {
	[ -n "$MOVED_TMP" ] && [ -n "$CHK_MOVED" ] || return 1
	KENV_MOVED="$CHK_MOVED" KENV_KEPT="$CHK_KEPT" _kenv_split "$ENV_FILE" "$MOVE_NAMES" >/dev/null 2>&1 &&
		cmp -s "$CHK_MOVED" "$MOVED_TMP"
}
# Undo this run's .env.keycloak and backup, but only while .env still matches the
# backup or still holds the moved lines: once .env has been replaced, or edited
# to drop them, they may hold the only copy of the moved lines.
rollback_move() {
	local i
	[ "$MOVE_DONE" = 0 ] && [ "${#MOVE_CREATED[@]}" -gt 0 ] || return 0
	if ! { [ -f "$BACKUP" ] && [ ! -L "$BACKUP" ] && cmp -s "$ENV_FILE" "$BACKUP"; } && ! env_holds_moved; then
		say "kept $(inline "$(printf '%s\n' "${MOVE_CREATED[@]}")"): .env no longer holds the lines this run moved, so these files may be their only copy. Compare them with .env by hand."
		return 0
	fi
	for ((i = ${#MOVE_CREATED[@]} - 1; i >= 0; i--)); do rm -f -- "${MOVE_CREATED[$i]}"; done
	MOVE_CREATED=()
}
move_on_exit() {
	local status=$?
	trap - EXIT INT TERM HUP
	rollback_move
	cleanup_tmps
	exit "$status"
}
# Bash skips the EXIT trap when Ctrl-C kills it, so INT, TERM and HUP clean up
# here, then re-raise the signal so the caller sees the right status.
move_on_signal() {
	trap - EXIT INT TERM HUP
	rollback_move
	cleanup_tmps
	kill -s "$1" "$$"
	exit "$2"
}

# newtmp VAR: a new mode-600 file named like the backup (`.env.bak*`), so one left
# by a run killed with SIGKILL is still gitignored. Removed on exit.
newtmp() {
	local t
	t="$(mktemp "$BACKUP.tmp-XXXXXX" 2>/dev/null)" ||
		die "could not create a temporary file in $ROOT. Nothing was changed."
	TMPS+=("$t")
	printf -v "$1" '%s' "$t"
}

# refuse_symlinked_env: .env is a symlink. Name the checkout that holds the file.
refuse_symlinked_env() {
	local target="$ENV_FILE" link dir i=0
	while [ -L "$target" ] && [ "$i" -lt 40 ]; do
		link="$(readlink "$target")"
		case "$link" in /*) target="$link" ;; *) target="$(dirname "$target")/$link" ;; esac
		i=$((i + 1))
	done
	if [ -L "$target" ] || [ ! -f "$target" ]; then
		die "$ENV_FILE is a symlink that doesn't lead to a regular file (dangling, a loop or not a file). Nothing was changed."
	fi
	dir="$(cd "$(dirname "$target")" 2>/dev/null && pwd -P)" ||
		die "$ENV_FILE is a symlink to $target, whose directory can't be reached. Nothing was changed."
	die "$ENV_FILE is a symlink to $dir/$(basename "$target"). Run --move against the checkout that holds the file, so .env.keycloak sits next to it: OPENCG_ROOT=$(printf '%q' "$dir") scripts/keycloak-env.sh --move. Nothing was changed."
}

# kgit ARGS: git in $ROOT's own repository; GIT_DIR and the like would point
# the ignore check at another one.
kgit() { env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git -C "$ROOT" "$@"; }

# git_guard: refuse unless git ignores .env.keycloak, the backup and its temporary
# files wherever $ROOT is (or might be) a Git checkout.
git_guard() {
	local d repo="" out f common
	d="$(cd "$ROOT" && pwd -P)"
	while :; do
		if [ -e "$d/.git" ]; then repo="$d"; break; fi
		[ "$d" != / ] || break
		d="$(dirname "$d")"
	done
	if ! command -v git >/dev/null 2>&1; then
		[ -z "$repo" ] || die "$repo is a Git checkout, but git isn't installed, so --move can't check that .env.keycloak and its backups are ignored. Nothing was changed."
		return 0
	fi
	if ! out="$(kgit rev-parse --is-inside-work-tree 2>&1)" || [ "$out" != true ]; then
		[ -n "$repo" ] || return 0
		die "git can't confirm that $ROOT ignores .env.keycloak and its backups ($(printf '%s\n' "$out" | head -n 1)). Fix that, for example with \`git config --global --add safe.directory\`, then run --move again. Nothing was changed."
	fi
	for f in .env.keycloak .env.bak-keycloak-split .env.bak-keycloak-split.tmp-check; do
		kgit check-ignore -q -- "$f" 2>/dev/null && continue
		common="$(kgit rev-parse --git-common-dir 2>/dev/null || true)"
		{ [ -n "$common" ] && common="$(cd "$ROOT" && cd "$common" 2>/dev/null && pwd -P)"; } || common=".git"
		die "git in $ROOT does not ignore $f (or tracks it), so it could be committed. Add \`.env.keycloak\` and \`.env.bak*\` lines to .gitignore, or to $common/info/exclude (it applies to every worktree), then run --move again. Nothing was changed."
	done
}

# file_info FILE: "MODE GID LINKS" (GNU stat, else BSD stat).
file_info() { stat -c '%a %g %h' "$1" 2>/dev/null || stat -f '%Lp %g %l' "$1" 2>/dev/null; }

# --move: cut the active assignments of the moved names out of .env into a new
# .env.keycloak (mode 600), word for word and in order, after backing up .env to
# .env.bak-keycloak-split with its mode and group. Prints names only.
#   - Every check runs before the first write, and every temporary file is
#     created before it too, so a refusal changes nothing.
#   - A failure or an INT, TERM or HUP before .env is replaced removes this run's
#     .env.keycloak and backup again (rollback_move).
#   - Safe to re-run: done, there is nothing to move; killed (SIGKILL, power loss)
#     after .env.keycloak was written, it finishes.
move_lines() {
	local example="$KC_EXAMPLE" names info status f fi env_mode env_group env_links
	local snap_tmp kept_tmp bak_tmp kc_tmp env_tmp moved_names missing left resume=0
	local all changed

	[ ! -L "$ENV_FILE" ] || refuse_symlinked_env
	[ -e "$ENV_FILE" ] || die "$ENV_FILE not found. Run \`cp .env.example .env\` first."
	[ -f "$ENV_FILE" ] || die "$ENV_FILE is not a regular file. Nothing was changed."
	[ -O "$ENV_FILE" ] || die "$ENV_FILE belongs to another user. Run --move as its owner, so the rewritten file keeps its owner. Nothing was changed."
	[ -r "$ENV_FILE" ] || die "$ENV_FILE is not readable. Nothing was changed."
	for f in "$KC_FILE" "$BACKUP"; do
		if [ -L "$f" ] || { [ -e "$f" ] && [ ! -f "$f" ]; }; then
			die "$f is a symlink or not a regular file. --move needs a regular file there, or nothing, so move it aside and run --move again. Nothing was changed."
		fi
	done
	# A checkout older than this change has no example; the names come from the
	# script's own checkout then.
	[ -f "$example" ] || example="$SCRIPT_ROOT/.env.keycloak.example"
	[ -f "$example" ] || die "no .env.keycloak.example in $ROOT or next to this script. Nothing was changed."
	names="$(kenv_names "$example")"
	[ -n "$names" ] || die "$example assigns no variables. Nothing was changed."
	[ -w "$ROOT" ] || die "$ROOT is not writable, so .env.keycloak and the backup can't be created there. Nothing was changed."
	git_guard
	fi="$(file_info "$ENV_FILE" || true)"
	read -r env_mode env_group env_links <<<"$fi"
	case "$env_mode:$env_group:$env_links" in
	[0-7][0-7][0-7]:[0-9]*:[0-9]* | [0-7][0-7][0-7][0-7]:[0-9]*:[0-9]*) ;;
	*) die "could not read the mode and group of $ENV_FILE. Nothing was changed." ;;
	esac
	# Replacing .env would leave another hard link with the old lines, secrets included.
	[ "$env_links" = 1 ] || die "$ENV_FILE has $env_links hard links. --move replaces the file, so the other links would keep the Keycloak secrets: make them symlinks first. Nothing was changed."

	trap move_on_exit EXIT
	trap 'move_on_signal INT 130' INT
	trap 'move_on_signal TERM 143' TERM
	trap 'move_on_signal HUP 129' HUP
	take_lock
	newtmp snap_tmp
	newtmp MOVED_TMP
	newtmp kept_tmp
	newtmp bak_tmp
	newtmp kc_tmp
	newtmp env_tmp
	newtmp CHK_MOVED
	newtmp CHK_KEPT
	MOVE_NAMES="$names"

	# Everything below works on this copy; .env must still match it when it is
	# replaced, so an editor's save made meanwhile is never lost.
	cat "$ENV_FILE" >"$snap_tmp" 2>/dev/null || die "could not read $ENV_FILE. Nothing was changed."
	if ! info="$(kenv_check "$snap_tmp")"; then
		die "$(syntax_problem .env "$info"), so Compose can't read the file. Fix that line, then run --move again. Nothing was changed."
	fi
	status=0
	info="$(KENV_MOVED="$MOVED_TMP" KENV_KEPT="$kept_tmp" _kenv_split "$snap_tmp" "$names")" || status=$?
	if [ "$status" = 4 ]; then
		die "line ${info##* } of .env (${info% *}) starts a quoted value that continues on the next line. --move only handles one-line values: move the Keycloak lines by hand (see $MIGRATION). Nothing was changed."
	fi
	[ "$status" = 0 ] || die "could not split $ENV_FILE. Nothing was changed."
	[ $(($(wc -c <"$MOVED_TMP") + $(wc -c <"$kept_tmp"))) -eq "$(wc -c <"$snap_tmp")" ] ||
		die "could not split $ENV_FILE without losing bytes (is the disk full?). Nothing was changed."
	if [ ! -s "$MOVED_TMP" ]; then
		# A run killed after replacing .env leaves nothing to move, but may have
		# left its temporary files.
		remove_leftovers
		if [ -e "$KC_FILE" ]; then
			say "nothing to move: .env assigns none of the Keycloak secrets, and .env.keycloak exists."
		else
			say "nothing to move: .env assigns none of the Keycloak secrets. With the bundled Keycloak in dev or test, \`make up-d\` creates .env.keycloak from .env.keycloak.example; otherwise copy the example and set real values."
		fi
		return 0
	fi
	moved_names="$(kenv_names "$MOVED_TMP")"

	# Compose reads .env.keycloak after .env, so a moved line could see a variable
	# assigned later in .env, and a line left in .env can't see a moved one. Every
	# variable must resolve as before, with the shell's copies of the variables
	# .env assigns left out so the files alone decide.
	all="$(kenv_names "$snap_tmp")"
	if ! changed="$(
		while IFS= read -r f; do [ "$f" = PATH ] || unset "$f" 2>/dev/null || true; done <<<"$all"
		before="$(_kenv_dump "$snap_tmp")" &&
			after="$({ _kenv_dump "$kept_tmp" && _kenv_dump "$kept_tmp" "$MOVED_TMP"; } | LC_ALL=C sort)" || exit 1
		LC_ALL=C comm -3 <(printf '%s\n' "$before") <(printf '%s\n' "$after") |
			awk -F '\t' '{ print ($1 == "" ? $2 : $1) }' | LC_ALL=C sort -u
	)"; then
		die "could not check that moving the lines keeps every value. Nothing was changed."
	fi
	if [ -n "$changed" ]; then
		die "moving the Keycloak lines would change the value Compose gives $(inline "$changed"): a moved line refers to a variable assigned later in .env, or a line left in .env refers to a moved variable. Move the Keycloak lines by hand and adjust those references (see $MIGRATION). Nothing was changed."
	fi

	# An existing .env.keycloak is only accepted when it holds exactly these lines,
	# which means an earlier --move was killed before it replaced .env.
	if [ -e "$KC_FILE" ]; then
		if [ -O "$KC_FILE" ] && cmp -s "$MOVED_TMP" "$KC_FILE"; then
			resume=1
		else
			die ".env.keycloak already exists, and .env still assigns $(inline "$moved_names"). Merge them by hand: keep one line per name in .env.keycloak, delete them from .env, then run \`scripts/keycloak-env.sh\` to check. See $MIGRATION. Nothing was changed."
		fi
	fi
	if [ -e "$BACKUP" ]; then
		cmp -s "$snap_tmp" "$BACKUP" ||
			die "$BACKUP already exists and differs from .env, so it may be the only copy of an older .env. Move it aside, then run --move again. Nothing was changed."
	fi
	remove_leftovers

	# Writes. Each file is written into a mode-600 temporary file, given its mode
	# and group, and renamed into place; `mv -n` never replaces a file that
	# appeared meanwhile.
	if [ ! -e "$BACKUP" ]; then
		{ cat "$snap_tmp" >"$bak_tmp" && chgrp "$env_group" "$bak_tmp" && chmod "$env_mode" "$bak_tmp"; } 2>/dev/null &&
			mv -n "$bak_tmp" "$BACKUP" 2>/dev/null && [ ! -e "$bak_tmp" ] ||
			die "could not back up .env to $BACKUP. Nothing was changed."
		MOVE_CREATED+=("$BACKUP")
		cmp -s "$snap_tmp" "$BACKUP" || die "the backup $BACKUP does not match .env. Nothing was changed."
	fi
	if [ "$resume" = 0 ]; then
		{ cat "$MOVED_TMP" >"$kc_tmp" && chmod 600 "$kc_tmp"; } 2>/dev/null &&
			mv -n "$kc_tmp" "$KC_FILE" 2>/dev/null && [ ! -e "$kc_tmp" ] ||
			die "could not create $KC_FILE. Nothing was changed."
		MOVE_CREATED+=("$KC_FILE")
		cmp -s "$MOVED_TMP" "$KC_FILE" || die "$KC_FILE does not hold the moved lines. Nothing was changed."
	fi
	{ cat "$kept_tmp" >"$env_tmp" && chgrp "$env_group" "$env_tmp" && chmod "$env_mode" "$env_tmp"; } 2>/dev/null &&
		cmp -s "$kept_tmp" "$env_tmp" || die "could not prepare the new .env. Nothing was changed."
	if [ "$resume" = 1 ]; then
		chmod 600 "$KC_FILE" 2>/dev/null ||
			die "could not set $KC_FILE to mode 600. .env is unchanged and .env.keycloak still holds the moved lines; fix the cause and run --move again."
	fi
	# The backup and .env.keycloak must reach the disk before the rename drops the
	# old .env. Portable tools offer only a global sync: on Linux it waits for the
	# writes; on macOS it starts them and doesn't flush the drive's cache.
	sync
	if ! cmp -s "$ENV_FILE" "$snap_tmp"; then
		die "$ENV_FILE changed while --move ran (did an editor save it?), so it was left as it is. Run --move again."
	fi
	if ! mv -f "$env_tmp" "$ENV_FILE" 2>/dev/null; then
		if [ "$resume" = 1 ]; then
			die "could not replace $ENV_FILE (check its flags, such as uchg, and the filesystem). .env is unchanged and .env.keycloak still holds the moved lines; fix the cause and run --move again."
		fi
		die "could not replace $ENV_FILE (check its flags, such as uchg, and the filesystem). Nothing was changed."
	fi
	MOVE_DONE=1

	left="$(LC_ALL=C comm -12 <(kenv_names "$ENV_FILE") <(printf '%s\n' "$names"))"
	[ -z "$left" ] || die "$(inline "$left") still assigned in .env after the move; restore it from $BACKUP and report this."

	say "moved to .env.keycloak (mode 600): $(inline "$moved_names")"
	say "removed those lines from .env. The previous .env is $BACKUP, with the same permissions (gitignored); delete it once the stack runs."
	missing="$(LC_ALL=C comm -13 <(printf '%s\n' "$moved_names") <(printf '%s\n' "$names"))"
	if [ -n "$missing" ]; then
		say "not in .env, so not moved: $(inline "$missing"). In dev or test, copy those lines from .env.keycloak.example if you use the bundled Keycloak; in staging or production, leave the smoke, dev-user and demo lines out."
	fi
}

[ "$#" -le 1 ] || die "usage: scripts/keycloak-env.sh [--keycloak | --move]"
mode=""
case "${1:-}" in
"") ;;
--keycloak) mode=keycloak ;;
--move) mode=move ;;
*) die "usage: scripts/keycloak-env.sh [--keycloak | --move]" ;;
esac
keycloak=0
[ "$mode" != keycloak ] || keycloak=1

if [ "$mode" = move ]; then
	move_lines
	exit 0
fi

# 1. .env
[ -f "$ENV_FILE" ] || die "$ENV_FILE not found. Run \`cp .env.example .env\` first."
[ -f "$KC_EXAMPLE" ] || die "$KC_EXAMPLE not found; this checkout predates the Keycloak env file."

moved="$(kenv_names "$KC_EXAMPLE")"
[ -n "$moved" ] || die "$KC_EXAMPLE assigns no variables"

# check_syntax FILE [EARLIER]: stop where Compose couldn't read FILE, naming the
# line and variable; Compose's own message can include the value.
check_syntax() {
	local out
	out="$(kenv_check "$@")" && return 0
	die "$(syntax_problem "$(basename "$1")" "$out"), so Compose can't read the file (and its error could show the value). Fix that line, then run this again."
}
check_syntax "$ENV_FILE"

# 2. Leftover Keycloak secrets in .env (names only).
leftover="$(LC_ALL=C comm -12 <(kenv_names "$ENV_FILE") <(printf '%s\n' "$moved"))"
if [ -n "$leftover" ]; then
	die "$(printf '%s' "$leftover" | tr '\n' ' ') still assigned in .env. These Keycloak secrets now live in .env.keycloak, which only Keycloak and Postgres read. Without the bundled Keycloak, delete these lines from .env; with it, move them to .env.keycloak, keeping their values (\`scripts/keycloak-env.sh --move\` does that). See $MIGRATION."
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
	check_syntax "$KC_FILE" "$ENV_FILE"
	version="$("$DOCKER" compose version --short 2>/dev/null || true)"
	version="${version#v}"
	if [ -n "$version" ] &&
		[ "$(printf '%s\n%s\n' "$MIN_COMPOSE" "$version" | LC_ALL=C sort -t. -k1,1n -k2,2n -k3,3n | head -n1)" != "$MIN_COMPOSE" ]; then
		die "Docker Compose $version is too old: .env.keycloak needs v$MIN_COMPOSE or later, because older versions silently ignore all but the last --env-file. Upgrade Docker Compose."
	fi
fi

[ "$keycloak" = 1 ] || exit 0

# 4. Keycloak's database. Resolve the password as Compose does: a set shell
# variable wins, even when empty; otherwise the last assignment in .env.keycloak,
# which can refer to variables in .env.
if [ -n "${OPENCG__KEYCLOAK__DB_PASSWORD+set}" ]; then
	db_password="$OPENCG__KEYCLOAK__DB_PASSWORD"
else
	db_password="$(kenv_get_after "$ENV_FILE" "$KC_FILE" OPENCG__KEYCLOAK__DB_PASSWORD || true)"
fi
[ -n "$db_password" ] ||
	die "OPENCG__KEYCLOAK__DB_PASSWORD is empty (shell or .env.keycloak). Set it as in .env.keycloak.example."
# 015_keycloak_db.sh sets the role's password, so a public one must never reach
# it outside dev and test, where Keycloak would refuse it only afterwards.
case "$environment:$db_password" in
dev:* | test:*) ;;
*:dev-only-*)
	die "OPENCG__KEYCLOAK__DB_PASSWORD (shell or .env.keycloak) still has a public dev-only- value from .env.keycloak.example, and OPENCG__ENVIRONMENT=$environment. Set a real password; Postgres was not touched."
	;;
esac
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
# On a new volume, the image runs its init scripts on a temporary server that
# listens only on the Unix socket, where the healthcheck can already pass. The
# final server is the first to accept TCP connections.
pg_wait="${KEYCLOAK_ENV_PG_WAIT:-60}"
case "$pg_wait" in "" | *[!0-9]*) die "KEYCLOAK_ENV_PG_WAIT must be a number of seconds (got '$pg_wait')." ;; esac
deadline=$((SECONDS + pg_wait))
until "${compose[@]}" exec -T postgres sh -c 'exec pg_isready -q -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' </dev/null; do
	[ "$SECONDS" -lt "$deadline" ] ||
		die "Postgres did not accept TCP connections within ${pg_wait}s (set KEYCLOAK_ENV_PG_WAIT to wait longer). Check \`make logs\`, then run this again."
	sleep 1
done
"${compose[@]}" exec -T postgres bash -s <"$ROOT/infra/postgres/init/015_keycloak_db.sh"
