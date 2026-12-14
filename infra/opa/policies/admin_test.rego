package opencg.admin_test

import data.opencg.admin
import data.opencg.common

read_actions := ["retrieve", "search.vector", "audit.read", "entity.read", "graph.read", "ingestion.read", "sandbox.chat", "sandbox.agent"]

write_actions := ["entity.tombstone", "entity.edit", "graph.write", "graph.import", "vocab.write", "ingestion.run", "audit.legal_hold", "audit.replay"]

# Reads that are not `*.read`, so readers don't get them.
admin_read_actions := ["audit.search"]

# Writes every role that can read may make (add-document-understanding).
reader_write_actions := ["entity.rate", "feedback.submit"]

# Decided by /retrieve before it hints at or forwards to the structured-data server.
routing_actions := ["route.structured"]

replay_as_actions := ["audit.replay_as"]

all_actions := array.concat(
	array.concat(read_actions, write_actions),
	array.concat(array.concat(array.concat(admin_read_actions, reader_write_actions), routing_actions), replay_as_actions),
)

decide(roles, action) := d if {
	d := admin.decision with input as {
		"principal": {"id": "tester", "roles": roles, "tenant": "default", "auth_method": "oidc"},
		"action": action,
		"resource": "r-1",
	}
}

test_reader_gets_reads if {
	every action in read_actions {
		decide(["reader"], action) == {
			"allow": true,
			"reason": "allowed",
			"package": "opencg.admin",
			"revision": common.revision,
		}
	}
}

test_reader_denied_writes if {
	every action in write_actions {
		d := decide(["reader"], action)
		d.allow == false
		d.reason == "insufficient_role"
	}
}

test_reader_denied_tombstone if {
	decide(["reader"], "entity.tombstone") == {
		"allow": false,
		"reason": "insufficient_role",
		"package": "opencg.admin",
		"revision": common.revision,
	}
}

test_reader_denied_entity_edit if {
	decide(["reader"], "entity.edit") == {
		"allow": false,
		"reason": "insufficient_role",
		"package": "opencg.admin",
		"revision": common.revision,
	}
	decide(["admin"], "entity.edit").allow == true
}

test_reader_and_admin_rate_understandings if {
	decide(["reader"], "entity.rate") == {
		"allow": true,
		"reason": "allowed",
		"package": "opencg.admin",
		"revision": common.revision,
	}
	decide(["admin"], "entity.rate").allow == true
	d := decide(["auditor"], "entity.rate")
	d.allow == false
	d.reason == "no_role"
}

test_reader_and_admin_submit_feedback if {
	decide(["reader"], "feedback.submit") == {
		"allow": true,
		"reason": "allowed",
		"package": "opencg.admin",
		"revision": common.revision,
	}
	decide(["admin"], "feedback.submit").allow == true
	d := decide(["auditor"], "feedback.submit")
	d.allow == false
	d.reason == "no_role"
}

test_reader_denied_admin_reads if {
	every action in admin_read_actions {
		decide(["reader"], action) == {
			"allow": false,
			"reason": "insufficient_role",
			"package": "opencg.admin",
			"revision": common.revision,
		}
	}
}

test_legal_only_principal_cannot_search_or_hold_audit if {
	every action in ["audit.search", "audit.legal_hold"] {
		d := decide(["legal"], action)
		d.allow == false
		d.reason == "insufficient_role"
	}
}

decide_as(roles, tenant, target_tenant, target_roles) := d if {
	d := admin.decision with input as {
		"principal": {"id": "tester", "roles": roles, "tenant": tenant, "auth_method": "oidc"},
		"action": "audit.replay_as",
		"resource": sprintf("%s/bob", [target_tenant]),
		"target": {"tenant": target_tenant, "principal": "bob", "roles": target_roles},
	}
}

test_admin_gets_everything if {
	every action in array.concat(array.concat(read_actions, write_actions), admin_read_actions) {
		decide(["admin"], action).allow == true
	}
	decide_as(["admin"], "default", "default", ["admin"]).allow == true
}

test_replay_as_allows_same_tenant_subset_roles if {
	d := decide_as(["admin", "reader"], "default", "default", ["reader"])
	d == {
		"allow": true,
		"reason": "allowed",
		"package": "opencg.admin",
		"revision": common.revision,
	}
	decide_as(["admin"], "default", "default", []).allow == true
}

test_replay_as_denies_cross_tenant if {
	d := decide_as(["admin", "reader"], "acme", "default", ["reader"])
	d == {
		"allow": false,
		"reason": "cross_tenant",
		"package": "opencg.admin",
		"revision": common.revision,
	}
}

test_replay_as_denies_missing_target if {
	d := decide(["admin"], "audit.replay_as")
	d.allow == false
	d.reason == "cross_tenant"
}

test_replay_as_denies_role_escalation if {
	d := decide_as(["admin", "reader"], "default", "default", ["reader", "legal"])
	d == {
		"allow": false,
		"reason": "role_escalation",
		"package": "opencg.admin",
		"revision": common.revision,
	}
}

test_replay_as_checks_guards_before_role_check if {
	d_tenant := decide_as(["reader"], "acme", "default", ["reader"])
	d_tenant.allow == false
	d_tenant.reason == "cross_tenant"
	d_esc := decide_as(["reader"], "default", "default", ["reader", "legal"])
	d_esc.allow == false
	d_esc.reason == "role_escalation"
	d_role := decide_as(["reader"], "default", "default", ["reader"])
	d_role.allow == false
	d_role.reason == "insufficient_role"
}

test_structured_routing_is_admin_only if {
	decide(["reader"], "route.structured") == {
		"allow": false,
		"reason": "insufficient_role",
		"package": "opencg.admin",
		"revision": common.revision,
	}
	decide(["reader", "legal"], "route.structured").allow == false
	decide(["admin"], "route.structured").allow == true
}

test_every_configured_action_is_tested if {
	configured := {a | some a, _ in data.actions}
	configured == {a | some a in all_actions}
}

test_unknown_action_denied if {
	decide(["admin"], "entity.purge") == {
		"allow": false,
		"reason": "unknown_action",
		"package": "opencg.admin",
		"revision": common.revision,
	}
	decide([], "entity.purge").reason == "unknown_action"
}

test_missing_action_denied if {
	d := admin.decision with input as {"principal": {"id": "x", "roles": ["admin"]}}
	d.allow == false
	d.reason == "unknown_action"
}

test_empty_roles_get_no_role if {
	decide([], "retrieve") == {
		"allow": false,
		"reason": "no_role",
		"package": "opencg.admin",
		"revision": common.revision,
	}
}

test_unrecognised_roles_get_no_role if {
	decide(["viewer"], "entity.read").reason == "no_role"
}

test_legal_only_principal_is_known_but_cannot_act if {
	decide(["legal"], "retrieve") == {
		"allow": false,
		"reason": "insufficient_role",
		"package": "opencg.admin",
		"revision": common.revision,
	}
}

test_no_input_denied_as_unknown_action if {
	d := admin.decision with input as {}
	d == {"allow": false, "reason": "unknown_action", "package": "opencg.admin", "revision": common.revision}
}

test_reader_may_use_the_sandbox if {
	decide(["reader"], "sandbox.chat").allow == true
}

test_sandbox_narrowed_in_data_denies_readers if {
	d := admin.decision with input as {
		"principal": {"id": "tester", "roles": ["reader"], "tenant": "default", "auth_method": "oidc"},
		"action": "sandbox.chat",
	}
		with data.actions as {"sandbox.chat": ["admin"]}
	d.allow == false
	d.reason == "insufficient_role"
}

test_reader_may_run_the_agent if {
	decide(["reader"], "sandbox.agent").allow == true
}

test_agent_is_separate_from_chat if {
	d := admin.decision with input as {
		"principal": {"id": "tester", "roles": ["reader"], "tenant": "default", "auth_method": "oidc"},
		"action": "sandbox.agent",
	}
		with data.actions as {"sandbox.chat": ["reader"], "sandbox.agent": ["admin"]}
	d.allow == false
	d.reason == "insufficient_role"
}
