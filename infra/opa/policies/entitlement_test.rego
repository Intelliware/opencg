package opencg.entitlement_test

import data.opencg.entitlement

principal(roles) := {"id": "tester", "roles": roles, "tenant": "default", "auth_method": "oidc"}

candidate(id, classification) := {
	"entity_id": id,
	"classification": classification,
	"source": "git",
	"source_uri": "https://example.test/repo",
	"tenant": "default",
}

# One candidate through the whole policy; returns {"allow", "reason"}.
decide_one(roles, classification) := d if {
	result := entitlement.decisions with input as {
		"principal": principal(roles),
		"request": {"tool": "retrieve_for_context", "correlation_id": "c-1"},
		"candidates": [candidate("e1", classification)],
	}
	d := result.decisions.e1
}

# The same, with the base data only: what every deployment but the demo stack
# loads (the demo overlay, infra/opa/demo/, masked out).
base_decide_one(roles, classification) := d if {
	d := decide_one(roles, classification) with data.demo as {}
}

test_public_and_internal_allowed_to_reader if {
	decide_one(["reader"], "public") == {"allow": true, "reason": "allowed"}
	decide_one(["reader"], "internal") == {"allow": true, "reason": "allowed"}
}

test_public_and_internal_allowed_to_admin if {
	decide_one(["admin"], "public") == {"allow": true, "reason": "allowed"}
	decide_one(["admin"], "internal") == {"allow": true, "reason": "allowed"}
}

test_confidential_legal_denied_without_legal if {
	decide_one(["reader"], "confidential:legal") == {"allow": false, "reason": "classification_restricted"}
	decide_one(["admin", "reader"], "confidential:legal") == {"allow": false, "reason": "classification_restricted"}
}

test_confidential_legal_allowed_with_legal if {
	decide_one(["reader", "legal"], "confidential:legal") == {"allow": true, "reason": "allowed"}
}

# Demo domains (add-showcase-seed-packs), from the demo overlay: each domain role
# opens only its own confidential content, and never another domain's.
test_demo_domains_allowed_only_with_their_role if {
	every domain in ["wealth", "payments", "retail"] {
		decide_one(["reader", domain], concat(":", ["confidential", domain])) == {"allow": true, "reason": "allowed"}
		decide_one(["reader"], concat(":", ["confidential", domain])) == {"allow": false, "reason": "classification_restricted"}
	}
}

test_demo_domain_roles_do_not_cross if {
	decide_one(["reader", "wealth"], "confidential:retail") == {"allow": false, "reason": "classification_restricted"}
	decide_one(["reader", "payments"], "confidential:wealth") == {"allow": false, "reason": "classification_restricted"}
	decide_one(["reader", "retail"], "confidential:payments") == {"allow": false, "reason": "classification_restricted"}
	decide_one(["reader", "wealth", "payments", "retail"], "confidential:legal") == {"allow": false, "reason": "classification_restricted"}
}

# Corpus divisions (add-demo-corpus), from the demo overlay: every Juniper Bay
# division is a confidential domain that its own role opens, and no other
# division's role does.
corpus_divisions := [
	"capital-markets", "commercial", "compliance", "corporate", "digital", "finance", "hr",
	"insurance", "payments", "retail", "risk", "technology", "treasury", "wealth",
]

test_corpus_divisions_allowed_only_with_their_role if {
	every domain in corpus_divisions {
		decide_one(["reader", domain], concat(":", ["confidential", domain])) == {"allow": true, "reason": "allowed"}
		decide_one(["reader"], concat(":", ["confidential", domain])) == {"allow": false, "reason": "classification_restricted"}
	}
}

test_corpus_division_roles_do_not_cross if {
	every role in corpus_divisions {
		every domain in corpus_divisions {
			cross_division_denied(role, domain)
		}
	}
}

cross_division_denied(role, domain) if role == domain

cross_division_denied(role, domain) if {
	role != domain
	decide_one(["reader", role], concat(":", ["confidential", domain])) == {"allow": false, "reason": "classification_restricted"}
}

# Without the demo overlay, a demo division is an unknown domain: an IdP group
# that happens to be called `hr` or `finance` opens nothing confidential.
test_base_data_grants_no_demo_division if {
	count(data.demo.confidential_domains) >= count(corpus_divisions)
	every domain in data.demo.confidential_domains {
		not domain in data.confidential_domains
		base_decide_one(["reader", domain], concat(":", ["confidential", domain])) == {"allow": false, "reason": "unknown_classification"}
		base_decide_one(["admin", domain], concat(":", ["confidential", domain])) == {"allow": false, "reason": "unknown_classification"}
		base_decide_one([domain], concat(":", ["confidential", domain])) == {"allow": false, "reason": "unknown_classification"}
		base_decide_one([domain], "internal") == {"allow": false, "reason": "no_role"}
	}
}

test_base_data_keeps_legal if {
	base_decide_one(["reader", "legal"], "confidential:legal") == {"allow": true, "reason": "allowed"}
}

test_every_corpus_division_is_in_the_demo_overlay if {
	every domain in corpus_divisions {
		domain in data.demo.confidential_domains
	}
}

test_legal_only_principal_gets_legal_content_but_not_internal if {
	decide_one(["legal"], "confidential:legal") == {"allow": true, "reason": "allowed"}
	decide_one(["legal"], "internal") == {"allow": false, "reason": "classification_restricted"}
}

test_unknown_classification_denied_whatever_the_roles if {
	decide_one(["admin", "reader", "legal"], "secret") == {"allow": false, "reason": "unknown_classification"}
	decide_one([], "secret") == {"allow": false, "reason": "unknown_classification"}
}

test_undeclared_confidential_domain_is_unknown if {
	# `marketing` is not in confidential_domains, so holding a role `marketing` does not help.
	decide_one(["reader", "marketing"], "confidential:marketing") == {"allow": false, "reason": "unknown_classification"}
	decide_one(["reader", "legal"], "confidential:") == {"allow": false, "reason": "unknown_classification"}
	decide_one(["reader", "legal"], "confidential:legal:x") == {"allow": false, "reason": "unknown_classification"}
}

test_classification_is_case_sensitive if {
	decide_one(["reader"], "Internal") == {"allow": false, "reason": "unknown_classification"}
}

test_missing_classification_is_unknown if {
	result := entitlement.decisions with input as {
		"principal": principal(["reader"]),
		"request": {"tool": "retrieve_for_context", "correlation_id": "c-1"},
		"candidates": [{"entity_id": "e1", "source": "git", "source_uri": "x", "tenant": "default"}],
	}
	result.decisions.e1 == {"allow": false, "reason": "unknown_classification"}
}

# Tenant backstop (add-multi-tenancy-foundations D7): checked before classification and role.
test_matching_tenant_is_decided_on_classification if {
	decide_one(["reader"], "internal") == {"allow": true, "reason": "allowed"}
}

test_mismatched_tenant_denied_whatever_the_roles_and_classification if {
	every c in ["public", "internal", "confidential:legal", "secret"] {
		tenant_decision(["admin", "reader", "legal"], c, "acme") == {"allow": false, "reason": "tenant_mismatch"}
	}
	tenant_decision([], "internal", "acme") == {"allow": false, "reason": "tenant_mismatch"}
}

test_missing_or_empty_tenant_is_a_mismatch if {
	result := entitlement.decisions with input as {
		"principal": principal(["reader"]),
		"candidates": [
			{"entity_id": "missing", "classification": "internal"},
			{"entity_id": "empty", "classification": "internal", "tenant": ""},
			{"entity_id": "wrong_type", "classification": "internal", "tenant": 7},
			{"entity_id": "unknown_class", "classification": "secret"},
		],
	}
	every id in ["missing", "empty", "wrong_type", "unknown_class"] {
		result.decisions[id] == {"allow": false, "reason": "tenant_mismatch"}
	}
}

test_principal_without_tenant_matches_nothing if {
	result := entitlement.decisions with input as {
		"principal": {"id": "tester", "roles": ["reader"]},
		"candidates": [candidate("e1", "internal")],
	}
	result.decisions.e1 == {"allow": false, "reason": "tenant_mismatch"}
}

tenant_decision(roles, classification, tenant) := d if {
	result := entitlement.decisions with input as {
		"principal": principal(roles),
		"candidates": [object.union(candidate("e1", classification), {"tenant": tenant})],
	}
	d := result.decisions.e1
}

test_empty_roles_get_no_role if {
	decide_one([], "internal") == {"allow": false, "reason": "no_role"}
	decide_one([], "confidential:legal") == {"allow": false, "reason": "no_role"}
}

test_unrecognised_roles_get_no_role if {
	decide_one(["viewer", "marketing"], "public") == {"allow": false, "reason": "no_role"}
}

test_missing_roles_get_no_role if {
	result := entitlement.decisions with input as {
		"principal": {"id": "tester", "tenant": "default"},
		"candidates": [candidate("e1", "internal")],
	}
	result.decisions.e1 == {"allow": false, "reason": "no_role"}
}

test_batch_decides_each_candidate_and_echoes_package_and_revision if {
	result := entitlement.decisions with input as {
		"principal": principal(["reader"]),
		"request": {"tool": "retrieve_for_context", "correlation_id": "c-1"},
		"candidates": [
			candidate("a", "internal"),
			candidate("b", "confidential:legal"),
			candidate("c", "secret"),
			candidate("d", "public"),
		],
	}
	result == {
		"decisions": {
			"a": {"allow": true, "reason": "allowed"},
			"b": {"allow": false, "reason": "classification_restricted"},
			"c": {"allow": false, "reason": "unknown_classification"},
			"d": {"allow": true, "reason": "allowed"},
		},
		"package": "opencg.entitlement",
		"revision": data.demo.meta.revision,
	}
}

# Graph lineage joins each cited entity twice: as it stands now and as a
# snapshot under a synthetic `snapshot:<hash>` id with the classification it had
# when the row was written. Both are decided on classification alone, so a chunk
# reclassified to public after extraction still withholds the row.
test_graph_lineage_snapshot_is_decided_on_its_own_classification if {
	result := entitlement.decisions with input as {
		"principal": principal(["reader"]),
		"request": {"tool": "graph.lineage", "correlation_id": "c-1"},
		"candidates": [
			candidate("e1", "public"),
			candidate("snapshot:0123456789abcdef0123456789abcdef", "confidential:legal"),
		],
	}
	result.decisions.e1 == {"allow": true, "reason": "allowed"}
	result.decisions["snapshot:0123456789abcdef0123456789abcdef"] == {"allow": false, "reason": "classification_restricted"}
}

test_revision_is_the_base_one_without_the_demo_overlay if {
	result := entitlement.decisions with input as {"principal": principal(["reader"]), "candidates": []}
		with data.demo as {}
	result.revision == data.meta.revision
	data.meta.revision != data.demo.meta.revision
}

# The largest batch the pipeline sends: top_k x overfetch, capped at 200
# (improve-retrieval-basics, design D5). Every candidate gets its own decision.
test_two_hundred_candidates_decided_in_one_batch if {
	cands := [candidate(sprintf("e%d", [i]), cls) |
		some i in numbers.range(0, 199)
		cls := ["internal", "confidential:legal"][i % 2]
	]
	result := entitlement.decisions with input as {
		"principal": principal(["reader"]),
		"request": {"tool": "retrieve_for_context", "correlation_id": "c-200"},
		"candidates": cands,
	}
	count(result.decisions) == 200
	count([id | some id, d in result.decisions; d.allow]) == 100
	result.decisions.e0.allow
	not result.decisions.e1.allow
}

test_no_candidates_gives_empty_decisions if {
	result := entitlement.decisions with input as {"principal": principal(["reader"]), "candidates": []}
	result.decisions == {}
	result.package == "opencg.entitlement"
}

test_mapping_comes_from_data if {
	# An operator grants `internal` to a new role by editing data only.
	decide_one(["auditor"], "internal") == {"allow": true, "reason": "allowed"} with data.classifications as {
		"public": ["reader", "admin"],
		"internal": ["reader", "admin", "auditor"],
	}
}

# --- classification_filter (fix-entitled-list-paging, design D1 and D2) ---

filter_for(roles) := result if {
	result := entitlement.classification_filter with input as {
		"principal": principal(roles),
		"request": {"tool": "entity.list", "correlation_id": "c-1"},
	}
}

base_filter_for(roles) := result if {
	result := filter_for(roles) with data.demo as {}
}

test_filter_reader_gets_public_and_internal if {
	result := base_filter_for(["reader"])
	result == {
		"classifications": ["internal", "public"],
		"package": "opencg.entitlement",
		"revision": data.meta.revision,
	}
}

test_filter_reader_and_legal_adds_legal if {
	base_filter_for(["reader", "legal"]).classifications == ["confidential:legal", "internal", "public"]
}

test_filter_admin_gets_public_and_internal if {
	base_filter_for(["admin"]).classifications == ["internal", "public"]
}

test_filter_no_known_role_is_empty if {
	filter_for([]).classifications == []
	filter_for(["nobody"]).classifications == []
	filter_for(["viewer", "marketing"]).classifications == []
}

test_filter_missing_roles_is_empty if {
	result := entitlement.classification_filter with input as {"principal": {"id": "tester"}}
	result.classifications == []
}

test_filter_demo_overlay_domains if {
	filter_for(["reader", "compliance"]).classifications == ["confidential:compliance", "internal", "public"]
	filter_for(["reader", "wealth", "retail"]).classifications == [
		"confidential:retail", "confidential:wealth", "internal", "public",
	]
	not "confidential:compliance" in base_filter_for(["reader", "compliance"]).classifications
}

test_filter_echoes_package_and_demo_revision if {
	result := filter_for(["reader"])
	result.package == "opencg.entitlement"
	result.revision == data.demo.meta.revision
}

test_filter_comes_from_data if {
	base_filter_for(["auditor"]).classifications == ["internal"] with data.classifications as {
		"public": ["reader", "admin"],
		"internal": ["reader", "admin", "auditor"],
	}
}

# The classifications the agreement checks cover: every known one, plus an
# unknown one and malformed confidential ones.
agreement_classifications := {c |
	some c in entitlement.known_classifications
} | {"secret", "confidential:marketing", "confidential:"}

agreement_role_sets := [[], ["reader"], ["admin"], ["legal"], ["reader", "legal"], ["nobody"]]

# A classification is in classification_filter exactly when decide allows it.
test_filter_agrees_with_decisions if {
	every roles in agreement_role_sets {
		every c in agreement_classifications {
			filter_agrees(roles, c)
		}
	}
}

test_filter_agrees_with_decisions_on_base_data if {
	every roles in agreement_role_sets {
		every c in agreement_classifications {
			filter_agrees(roles, c) with data.demo as {}
		}
	}
}

test_filter_agrees_for_reader_legal_on_legal if {
	"confidential:legal" in filter_for(["reader", "legal"]).classifications
	decide_one(["reader", "legal"], "confidential:legal").allow
}

filter_agrees(roles, c) if {
	c in filter_for(roles).classifications
	decide_one(roles, c).allow
}

filter_agrees(roles, c) if {
	not c in filter_for(roles).classifications
	not decide_one(roles, c).allow
}

# Candidates that differ only in entity_id, source and source_uri get the
# same decision: entitlement depends only on classification and roles.
test_decision_ignores_entity_id_source_and_source_uri if {
	every roles in agreement_role_sets {
		every c in agreement_classifications {
			source_independent(roles, c)
		}
	}
}

source_independent(roles, c) if {
	result := entitlement.decisions with input as {
		"principal": principal(roles),
		"request": {"tool": "retrieve_for_context", "correlation_id": "c-1"},
		"candidates": [
			{"entity_id": "a", "classification": c, "source": "git", "source_uri": "https://example.test/a", "tenant": "default"},
			{"entity_id": "b", "classification": c, "source": "wiki", "source_uri": "https://wiki.test/b", "tenant": "default"},
			{"entity_id": "c", "classification": c, "source": "", "source_uri": "", "tenant": "default"},
		],
	}
	result.decisions.a == result.decisions.b
	result.decisions.b == result.decisions.c
}
