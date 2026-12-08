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
opencg-smoke-legal
opencg-smoke-reader
realm-management
security-admin-console'

die() {
	echo "idp-restrict-registration: $*" >&2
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

kc get clients -r "$realm" --fields clientId --format csv --noquotes >"$work/clients"
printf '%s\n' "$expected" | LC_ALL=C sort >"$work/expected"
LC_ALL=C sort -u "$work/clients" | LC_ALL=C comm -23 - "$work/expected" >"$work/unexpected"
if [ -s "$work/unexpected" ]; then
	echo "clients a fresh import does not create; delete any you did not register on purpose (Clients > <client> > Action > Delete):"
	sed 's/^/  /' "$work/unexpected"
else
	echo "the realm holds only the clients a fresh import creates"
fi

kc get clients -r "$realm" -q clientId=opencg-smoke --fields enabled --format csv --noquotes >"$work/smoke"
if [ "$(tr -d ' \n' <"$work/smoke")" = true ]; then
	die "opencg-smoke is enabled, so this realm was imported in dev or test and still holds the dev users and the smoke clients with their public secrets. Anonymous registration is off, but the realm is not fit for staging or production: recreate the keycloak database (docs/OPERATIONS.md, \"Turning off registration in an existing realm\")"
fi
