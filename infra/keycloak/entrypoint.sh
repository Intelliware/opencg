#!/bin/bash
# Entrypoint for the bundled Keycloak (compose service `keycloak`, profile `idp`).
#
# Chooses what to import and how to start from OPENCG__ENVIRONMENT (unset means
# production, like every other openCG service):
#
#   dev, test            start-dev --import-realm; imports the realm AND the dev
#                        users (alice, bob, carol, dave); smoke service accounts enabled;
#                        anonymous client registration on for local URIs
#   staging, production  start --import-realm (production mode, plain HTTP behind
#                        the operator's TLS proxy, X-Forwarded-* trusted); realm
#                        only: no users, smoke service accounts disabled,
#                        anonymous client registration off
#
# Keycloak's directory import reads <realm>-realm.json plus <realm>-users-N.json,
# so the committed files are copied into the import directory under those names,
# and the users file only in dev/test. Placeholders like ${OPENCG__...} in both
# files are resolved by Keycloak from this container's environment at import.
# The OPENCG_KEYCLOAK_* ones (one underscore) are set here, never by compose.
#
# Anonymous registration is switched by the realm's anonymous Max Clients Limit
# (OPENCG_KEYCLOAK_DCR_MAX_CLIENTS). Keycloak counts every client in the realm,
# so 0 refuses every anonymous request; administrators and initial access
# tokens are not subject to it. Never delete the anonymous policies instead:
# with none, Keycloak applies none.
#
# Import happens once, when the realm does not exist yet in Keycloak's database
# (strategy IGNORE_EXISTING). Changing OPENCG__ENVIRONMENT later does not add or
# remove users or change the registration policy: recreate the `keycloak`
# database for that, or for registration run `make idp-restrict-registration`
# (docs/OPERATIONS.md).
set -euo pipefail

src=/opt/opencg/keycloak
import_dir=/opt/keycloak/data/import
env="${OPENCG__ENVIRONMENT:-production}"

die() { echo "keycloak-entrypoint: $*" >&2; exit 1; }

# require EXAMPLE NAME...: each NAME must be set; the message names the example
# file that holds it (.env.keycloak.example for Keycloak's own secrets,
# .env.example for the settings it shares with the admin UI).
require() {
	local example="$1" name
	shift
	for name in "$@"; do
		[ -n "${!name:-}" ] || die "$name must be set (see $example)"
	done
}

case "$env" in
dev | test | staging | production) ;;
*) die "OPENCG__ENVIRONMENT must be dev, test, staging or production (got '$env')" ;;
esac

# KC_DB_PASSWORD and KC_BOOTSTRAP_ADMIN_PASSWORD come from OPENCG__KEYCLOAK__DB_PASSWORD
# and OPENCG__KEYCLOAK__ADMIN_PASSWORD in .env.keycloak (docker-compose.yml).
require ".env.keycloak.example: OPENCG__KEYCLOAK__DB_PASSWORD / OPENCG__KEYCLOAK__ADMIN_PASSWORD" \
	KC_DB_PASSWORD KC_BOOTSTRAP_ADMIN_PASSWORD
require ".env.example, bundled Keycloak section" OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET OPENCG__ADMIN_UI__PUBLIC_URL

mkdir -p "$import_dir"
rm -f "$import_dir"/*.json
cp "$src/realm-opencg.json" "$import_dir/opencg-realm.json"

case "$env" in
dev | test)
	require .env.keycloak.example \
		OPENCG__SMOKE__CLIENT_SECRET OPENCG__SMOKE_READER__CLIENT_SECRET OPENCG__SMOKE_LEGAL__CLIENT_SECRET OPENCG__SMOKE_ACME__CLIENT_SECRET \
		OPENCG__IDP__ALICE_PASSWORD OPENCG__IDP__BOB_PASSWORD OPENCG__IDP__CAROL_PASSWORD OPENCG__IDP__DAVE_PASSWORD
	# Optional (fix-legal-fixture-prune D2): an older .env.keycloak doesn't set it.
	[ -n "${OPENCG__SMOKE_PRUNE__CLIENT_SECRET:-}" ] ||
		export OPENCG__SMOKE_PRUNE__CLIENT_SECRET="$(cat /proc/sys/kernel/random/uuid)"
	export OPENCG__SMOKE_ACME__CLIENT_SECRET="$(cat /proc/sys/kernel/random/uuid)"
	export OPENCG__IDP__DAVE_PASSWORD="$(cat /proc/sys/kernel/random/uuid)"
	cp "$src/realm-opencg-dev-users.json" "$import_dir/opencg-users-0.json"
	export OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED=true
	export OPENCG_KEYCLOAK_DCR_MAX_CLIENTS=200
	registration="on for local URIs, max $OPENCG_KEYCLOAK_DCR_MAX_CLIENTS clients"
	echo "keycloak-entrypoint: OPENCG__ENVIRONMENT=$env: dev mode, importing the opencg realm with dev users"
	mode=(start-dev)
	;;
staging | production)
	# The dev-only-* values in .env.example and .env.keycloak.example (admin and
	# DB passwords, client secrets) are public; refuse them here. Every OPENCG__*
	# and KC_* variable is checked, including the Keycloak-only ones the openCG
	# services leave to their migration check. Names only, never values.
	leaked=()
	while IFS= read -r name; do
		case "$name" in OPENCG__* | KC_*) ;; *) continue ;; esac
		case "${!name}" in dev-only-*) leaked+=("$name") ;; esac
	done < <(compgen -e | sort)
	[ "${#leaked[@]}" -eq 0 ] ||
		die "${leaked[*]} still set to the publicly known dev-only-* value from .env.example or .env.keycloak.example, but OPENCG__ENVIRONMENT=$env. Set real secrets (in production, delete the unused smoke and dev-user lines from .env.keycloak), or OPENCG__ENVIRONMENT=dev for local use."
	# The smoke clients exist but are disabled; give them unguessable secrets
	# so an unset placeholder never becomes a known one.
	export OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED=false
	export OPENCG_KEYCLOAK_DCR_MAX_CLIENTS=0
	registration="off"
	export OPENCG__SMOKE__CLIENT_SECRET="$(cat /proc/sys/kernel/random/uuid)"
	export OPENCG__SMOKE_READER__CLIENT_SECRET="$(cat /proc/sys/kernel/random/uuid)"
	export OPENCG__SMOKE_LEGAL__CLIENT_SECRET="$(cat /proc/sys/kernel/random/uuid)"
	export OPENCG__SMOKE_PRUNE__CLIENT_SECRET="$(cat /proc/sys/kernel/random/uuid)"
	export KC_PROXY_HEADERS="${KC_PROXY_HEADERS:-xforwarded}"
	echo "keycloak-entrypoint: OPENCG__ENVIRONMENT=$env: production mode, importing the opencg realm without users"
	mode=(start)
	;;
esac
echo "keycloak-entrypoint: realm import sets anonymous client registration $registration (applies on first import only; an existing realm keeps its stored policy, see docs/OPERATIONS.md)"

exec /opt/keycloak/bin/kc.sh "${mode[@]}" --import-realm "$@"
