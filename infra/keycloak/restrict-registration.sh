#!/bin/sh
# Turns anonymous client registration off in an existing `opencg` realm, then
# lists the realm's clients that a fresh import does not create. Deletes nothing.
# Exits non-zero on a realm imported in dev or test (opencg-smoke enabled),
# after turning registration off, because that realm must be recreated.
#
# Runs INSIDE the keycloak container, fed on stdin by `make
# idp-restrict-registration`:
#   docker compose ... --profile idp exec -T keycloak sh -s < infra/keycloak/restrict-registration.sh
#
# A realm imported for staging or production after restrict-dynamic-client-registration
# already has the limit at 0; one imported earlier keeps 200 until this runs.
# It sets the anonymous Max Clients Limit to 0 (Keycloak counts every client, so
# 0 refuses every anonymous request). It never deletes the anonymous policies:
# with none, Keycloak applies none and registration is completely open.
#
# The image has sh, sed, grep, sort and comm but no awk, jq, python3 or curl.
# Signs in as the bootstrap admin from the container's environment, or as
# IDP_ADMIN_USER / IDP_ADMIN_PASSWORD when the Makefile passes them through.
# Passwords go through KC_CLI_PASSWORD, never argv; the kcadm config file (an
# admin token) is mode 600 and removed on exit.
set -eu

realm=opencg
kcadm=/opt/keycloak/bin/kcadm.sh
# What a fresh import of infra/keycloak/realm-opencg.json creates in Keycloak
# 26.8.1 (task 1.1). Keep in step with docs/OPERATIONS.md.
expected='account
account-console
admin-cli
broker
opencg-admin-ui
opencg-smoke
opencg-smoke-acme
opencg-smoke-legal
opencg-smoke-prune
opencg-smoke-reader
realm-management
security-admin-console'

die() {
	# Not echo: some sh builds expand the backslashes clean() prints.
	printf 'idp-restrict-registration: %s\n' "$*" >&2
	exit 1
}

umask 077
work="$(mktemp -d)"
# A second signal must not stop the removal: $work holds an admin token.
trap 'trap "" HUP INT TERM; rm -rf "$work"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
config="$work/kcadm.config"

if [ -n "${IDP_ADMIN_USER:-}" ]; then
	user="$IDP_ADMIN_USER" password="${IDP_ADMIN_PASSWORD:-}"
	[ -n "$password" ] || die "IDP_ADMIN_USER is set but IDP_ADMIN_PASSWORD is empty"
elif [ -n "${IDP_ADMIN_PASSWORD:-}" ]; then
	die "IDP_ADMIN_PASSWORD is set but IDP_ADMIN_USER is empty; set both, or neither to use the bootstrap admin"
else
	user="${KC_BOOTSTRAP_ADMIN_USERNAME:-}" password="${KC_BOOTSTRAP_ADMIN_PASSWORD:-}"
fi
[ -n "$user" ] && [ -n "$password" ] ||
	die "no admin credentials: set IDP_ADMIN_USER and IDP_ADMIN_PASSWORD, or use the admin console (docs/OPERATIONS.md)"

KC_CLI_PASSWORD="$password" "$kcadm" config credentials --config "$config" \
	--server http://localhost:8080 --realm master --user "$user" >/dev/null 2>"$work/err" ||
	die "cannot sign in to Keycloak's master realm as '$user' ($(tr '\n' ' ' <"$work/err")). If the bootstrap admin was replaced, set IDP_ADMIN_USER and IDP_ADMIN_PASSWORD."

kc() { "$kcadm" "$@" --config "$config" 2>"$work/err" || die "kcadm $1 failed: $(tr '\n' ' ' <"$work/err")"; }

kc get components -r "$realm" --fields id,providerId,subType --format csv --noquotes >"$work/components"
id=""
matches=0
while IFS=, read -r cid provider sub; do
	[ "$provider" = max-clients ] && [ "$sub" = anonymous ] || continue
	id="$cid"
	matches=$((matches + 1))
done <"$work/components"
[ "$matches" -eq 1 ] ||
	die "found $matches anonymous Max Clients Limit components in realm '$realm' (want 1); changed nothing. Restore it in the admin console: Clients > Client registration > Anonymous access polices."

kc get "components/$id" -r "$realm" --fields 'config(max-clients)' --format csv --noquotes >"$work/before"
before="$(tr -d '[]" \n' <"$work/before")"
if [ "$before" = 0 ]; then
	echo "anonymous client registration is already off in realm '$realm' (Max Clients Limit 0)"
else
	kc update "components/$id" -r "$realm" -s 'config.max-clients=["0"]'
	kc get "components/$id" -r "$realm" --fields 'config(max-clients)' --format csv --noquotes >"$work/after"
	[ "$(tr -d '[]" \n' <"$work/after")" = 0 ] || die "the Max Clients Limit did not change; check it in the admin console"
	echo "anonymous client registration is now off in realm '$realm' (Max Clients Limit ${before:-unset} -> 0)"
fi

# --- The client review ----------------------------------------------------------
# A registrant chooses a client's clientId, and on the native endpoint its
# internal id too, including line breaks and terminal escapes. So the list is
# read as JSON, where kcadm escapes every control character and each value stays
# on one line, and compared one client (internal id) at a time: never by sorting
# lines, which a name such as "account\nbroker" would split into two expected
# names. The number of clients read must equal the number of objects listed.
# Names are printed with every byte outside printable ASCII written as \xHH.

# A sed script writing every byte outside printable ASCII (but newline, which
# never reaches it) as \xHH. The values are still JSON-escaped, where a
# backslash is never followed by x, so the output is reversible: distinct IDs
# print distinctly.
i=1
while [ "$i" -le 255 ]; do
	if [ "$i" -ne 10 ] && { [ "$i" -lt 32 ] || [ "$i" -gt 126 ]; }; then
		printf 's/%b/\\\\x%02X/g\n' "\\0$(printf %03o "$i")" "$i"
	fi
	i=$((i + 1))
done >"$work/escape.sed"

# clean VALUE: VALUE with every byte outside printable ASCII written as \xHH.
clean() { printf '%s\n' "$1" | LC_ALL=C sed -f "$work/escape.sed"; }

# json_value LINE KEY: the raw (still JSON-escaped) value of `"KEY" : ...` on LINE.
json_value() {
	v="${1#*\"$2\" : }"
	v="${v%,}"
	case "$v" in \"*\") v="${v#\"}" v="${v%\"}" ;; esac
	printf '%s' "$v"
}

kc get clients -r "$realm" --fields id,clientId,enabled --format json >"$work/clients.json"
# Records are id, clientId, enabled joined by the unit separator, which JSON
# always escapes, so it never appears raw in a value.
sep="$(printf '\037')"
objects=0
: >"$work/clients"
cid="" name="" enabled=""
flush() {
	[ -n "$cid$name$enabled" ] || return 0
	printf '%s%s%s%s%s\n' "$cid" "$sep" "$name" "$sep" "$enabled" >>"$work/clients"
	cid="" name="" enabled=""
}
# kcadm ends the list without a newline, so the last line needs `|| [ -n ]`.
while IFS= read -r line || [ -n "$line" ]; do
	case "$line" in
	"[ {" | "}, {") flush; objects=$((objects + 1)) ;;
	"} ]") flush ;;
	'  "id" : '*) cid="$(json_value "$line" id)" ;;
	'  "clientId" : '*) name="$(json_value "$line" clientId)" ;;
	'  "enabled" : '*) enabled="$(json_value "$line" enabled)" ;;
	"" | "[ ]") ;;
	*) die "unexpected line in Keycloak's client list: $(clean "$line")" ;;
	esac
done <"$work/clients.json"
flush
read_count="$(grep -c '' "$work/clients")" || read_count=0
[ "$read_count" -eq "$objects" ] ||
	die "read $read_count clients but Keycloak listed $objects; review the clients in the admin console"

nl='
'
: >"$work/unexpected"
seen=""
while IFS="$sep" read -r cid name enabled; do
	[ -n "$cid" ] && [ -n "$name" ] || die "a client in Keycloak's list has no internal ID or clientId; review the clients in the admin console"
	case "$nl$expected$nl" in
	*"$nl$name$nl"*) seen="$seen$nl$name" ;;
	*) printf '  %s (internal ID %s)\n' "$(clean "$name")" "$(clean "$cid")" >>"$work/unexpected" ;;
	esac
done <"$work/clients"
if [ -s "$work/unexpected" ]; then
	echo "clients a fresh import does not create; delete any you did not register on purpose (Clients > <client> > Action > Delete):"
	cat "$work/unexpected"
else
	echo "the realm holds only the clients a fresh import creates"
fi
printf '%s\n' "$expected" | while IFS= read -r want; do
	case "$seen$nl" in *"$nl$want$nl"*) ;; *) echo "note: the expected client $want is missing" ;; esac
done

# --- A realm imported in dev or test ----------------------------------------------
# The four smoke clients and the users infra/keycloak/realm-opencg-dev-users.json
# seeds exist only in a realm imported in dev or test, with public secrets. A
# seeded user is matched by username or by email, since either may have been
# edited while the dev-only password stayed.
dev=""
for smoke in opencg-smoke opencg-smoke-reader opencg-smoke-legal opencg-smoke-prune opencg-smoke-acme; do
	LC_ALL=C grep -qx "[^$sep]*$sep$smoke${sep}true" "$work/clients" && dev="$dev client $smoke (enabled),"
done
for user in alice bob carol dave; do
	kc get users -r "$realm" -q "username=$user" -q exact=true --fields id --format json >"$work/user.json"
	if grep -q '"id"' "$work/user.json"; then
		dev="$dev user $user,"
		continue
	fi
	kc get users -r "$realm" -q "email=$user@example.com" -q exact=true --fields username --format json >"$work/user.json"
	if grep -q '"username"' "$work/user.json"; then
		dev="$dev user with email $user@example.com,"
	fi
done
if [ -n "$dev" ]; then
	die "this realm was imported in dev or test: it still holds${dev%,}, with their public dev-only secrets and passwords. Anonymous registration is off, but the realm is not fit for staging or production: recreate the keycloak database (docs/OPERATIONS.md, \"Turning off registration in an existing realm\")"
fi
