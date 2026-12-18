import type { ConceptLink } from "@opencg/shared";
import type { Meta, StoryObj } from "@storybook/react";

import { ConceptLinkRow } from "./ConceptLinkRow";

function link(over: Partial<ConceptLink>): ConceptLink {
  return {
    link_id: "l1",
    tenant: "default",
    concept_id: "c1",
    link_type: "documented_in",
    entity_id: "ent-1",
    origin: "extraction",
    state: "confirmed",
    evidence_entity_ids: [],
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...over,
  };
}

const noop = () => {};

export default {
  title: "Ontology/ConceptLinkRow",
  component: ConceptLinkRow,
  decorators: [(Story) => <div style={{ width: 520 }}><Story /></div>],
} satisfies Meta<typeof ConceptLinkRow>;
type Story = StoryObj<typeof ConceptLinkRow>;

export const EntityTarget: Story = {
  args: { link: link({}), target: { title: "Interac e-Transfer limits", source_uri: "https://wiki.example.com/payments/etransfer-limits" } },
};
export const IriTarget: Story = {
  args: {
    link: link({ entity_id: null, target_iri: "https://www.fintrac-canafe.canada.ca/guidance-directives/transaction-operation/Guide11/11-eng", label: "FINTRAC guidance" }),
  },
};
export const CandidateWithActions: Story = {
  args: {
    link: link({ state: "candidate" }),
    target: { title: "Wire cut-off times", source_uri: "https://wiki.example.com/payments/wire-cutoffs" },
    onPromote: noop,
    onReject: noop,
    onEdit: noop,
    loadLineage: async () => [],
  },
};
export const ConfirmedWithActions: Story = {
  args: { link: link({}), target: { title: "Wire cut-off times" }, onDemote: noop, onEdit: noop, onRemove: noop },
};
