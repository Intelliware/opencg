# Helpers shared by opencg.entitlement and opencg.admin.
#
# Every role, classification and action lives in data/opencg.json, so an
# operator changes who may see what without editing Rego. After editing either
# file run `make opa-revision`, then `make opa-test`.
package opencg.common

# The policy revision every decision echoes: SHA-256 of the policy and data
# files (see infra/opa/revision.py). `make opa-test` fails when it is stale.
# The demo overlay's revision also covers infra/opa/demo/, so a demo stack's
# audit rows name the rules it actually ran.
revision := data.demo.meta.revision if {
	data.demo.meta.revision
} else := data.meta.revision

# The domains `confidential:<domain>` may name. Only the demo stack loads
# infra/opa/demo/ (docker-compose.demo.yml), so the demo's divisions are never
# confidential domains in any other deployment.
confidential_domains contains domain if {
	some domain in data.confidential_domains
}

confidential_domains contains domain if {
	some domain in data.demo.confidential_domains
}

# The caller's roles as a set. A missing or malformed roles list is empty.
principal_roles := {r | some r in input.principal.roles; is_string(r)}

# Every role the policy grants something to. A principal holding none of them
# is authenticated but entitled to nothing (reason `no_role`).
known_roles contains role if {
	some roles in data.classifications
	some role in roles
}

known_roles contains role if {
	some roles in data.actions
	some role in roles
}

known_roles contains domain if {
	some domain in confidential_domains
}

has_known_role if {
	some role in principal_roles
	role in known_roles
}
