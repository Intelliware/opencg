# Per-candidate retrieval entitlement (design D8).
#
# CONTRACT: every decision in this package depends ONLY on the candidate's
# `tenant` and `classification` and the principal (its tenant and roles). No
# rule may read `entity_id`, `source`, `source_uri` or any other candidate
# attribute. The
# admin list and vector-search routes rely on this: they ask
# `classification_filter` once and filter rows in Postgres and Qdrant instead
# of sending each row here. entitlement_test.rego checks both properties; a
# policy that needs more attributes needs its own change to bring back
# per-row decisions on those routes.
#
# The pipeline sends ONE request per retrieval:
#
#   POST /v1/data/opencg/entitlement/decisions
#   {"input": {
#     "principal":  {"id": "...", "roles": [...], "tenant": "...", "auth_method": "oidc"},
#     "request":    {"tool": "retrieve_for_context", "correlation_id": "..."},
#     "candidates": [{"entity_id": "...", "classification": "internal",
#                     "source": "git", "source_uri": "...", "tenant": "default"}]
#   }}
#
# and reads `result`:
#
#   {"decisions": {"<entity_id>": {"allow": true, "reason": "allowed"}},
#    "package": "opencg.entitlement", "revision": "<meta.revision>"}
#
# Reasons, checked in this order:
#   tenant_mismatch         the candidate's `tenant` (the database row's, never
#                           the caller's) is missing, empty or not the
#                           principal's: denied whatever its classification
#                           or the principal's roles (add-multi-tenancy-foundations D7)
#   unknown_classification  the classification is not in data/opencg.json
#                           (`classifications`, or `confidential:<domain>` with
#                           <domain> in `confidential_domains`, or in the demo
#                           overlay's); denied whatever
#                           the principal's roles, so a typo never widens access
#   no_role                 the principal holds none of the roles the policy knows
#   allowed                 the principal holds a role the classification needs
#   classification_restricted  otherwise
#
# The caller's entitled classifications, for routes that filter in storage:
#
#   POST /v1/data/opencg/entitlement/classification_filter
#   {"input": {"principal": {...}, "request": {"tool": "entity.list", ...}}}
#
# returns, in `result`:
#
#   {"classifications": ["internal", "public"],
#    "package": "opencg.entitlement", "revision": "<meta.revision>"}
#
# the sorted classifications a candidate of the principal's own tenant could
# carry and be allowed. It is built from the same `known_classification` and
# `permitted` helpers as `decide`, and is empty for a principal with no known
# role. Routes that use it also scope their rows to the caller's tenant.
package opencg.entitlement

import data.opencg.common

confidential_prefix := "confidential:"

decisions := {
	"decisions": {c.entity_id: decide(c) | some c in input.candidates},
	"package": "opencg.entitlement",
	"revision": common.revision,
}

decide(candidate) := {"allow": r == "allowed", "reason": r} if {
	r := reason(candidate)
}

reason(candidate) := "tenant_mismatch" if {
	not same_tenant(candidate)
} else := class_reason(candidate)

# The decision on classification and roles alone (the tenant already matched).
class_reason(candidate) := "unknown_classification" if {
	not known_classification(candidate)
} else := "no_role" if {
	not common.has_known_role
} else := "allowed" if {
	permitted(candidate)
} else := "classification_restricted"

classification_filter := {
	"classifications": sort([c | some c in entitled_classifications]),
	"package": "opencg.entitlement",
	"revision": common.revision,
}

# Every known classification, each tested through `reason`, so the set can
# never disagree with the per-candidate decision.
entitled_classifications contains c if {
	some c in known_classifications
	class_reason({"classification": c}) == "allowed"
}

known_classifications contains c if {
	some c, _ in data.classifications
}

known_classifications contains c if {
	some domain in common.confidential_domains
	c := concat("", [confidential_prefix, domain])
}

known_classification(candidate) if {
	data.classifications[candidate.classification]
}

known_classification(candidate) if {
	domain := confidential_domain(candidate.classification)
	domain in common.confidential_domains
}

# `public`, `internal`, ...: any of the roles listed for the classification.
permitted(candidate) if {
	some role in data.classifications[candidate.classification]
	role in common.principal_roles
}

# `confidential:<domain>`: the role named <domain>.
permitted(candidate) if {
	domain := confidential_domain(candidate.classification)
	domain in common.confidential_domains
	domain in common.principal_roles
}

confidential_domain(classification) := domain if {
	is_string(classification)
	startswith(classification, confidential_prefix)
	domain := substring(classification, count(confidential_prefix), -1)
	domain != ""
}

# A candidate belongs to the principal's tenant only when both are non-empty
# strings and equal; a missing tenant on either side never matches.
same_tenant(candidate) if {
	is_string(candidate.tenant)
	candidate.tenant != ""
	candidate.tenant == input.principal.tenant
}
