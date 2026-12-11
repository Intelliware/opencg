// Compile-time wire checks (add-entity-descriptions): the description fields are
// optional, so a pipeline response from before the change still type-checks.
import type { EntityDescriptionEdit, EntityListItem, EntityRef } from "./index.js";

const before = {
  entity_id: "e1",
  tenant: "default",
  source: "git",
  source_uri: "git://x/README.md",
  classification: "internal",
  freshness_state: "fresh",
  updated_at: "2026-12-11T00:00:00Z",
} satisfies EntityListItem;

const after = {
  ...before,
  description: "How employees report suspected wrongdoing in confidence.",
  owner: "Chief Human Resources Officer",
  doc_type: "policy",
} satisfies EntityListItem;

const lineageEntry = {
  entity_id: "c1",
  source_uri: "git://x/README.md#chunk=0",
  description: null,
} satisfies EntityRef;

const reset = { description: null } satisfies EntityDescriptionEdit;

export const wireSamples = [before, after, lineageEntry, reset];
