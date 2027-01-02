import type { Meta, StoryObj } from "@storybook/react";

import { ConceptRelations } from "./ConceptRelations";

const peer = (id: string, name: string) => ({ concept_id: id, tenant: "default", name, state: "confirmed" as const, aliases: [], updated_at: "2026-12-01T00:00:00Z" });

export default { title: "Ontology/ConceptRelations", component: ConceptRelations } satisfies Meta<typeof ConceptRelations>;
type Story = StoryObj<typeof ConceptRelations>;

export const Default: Story = {
  args: {
    groups: [
      { type: "depends_on", items: [{ edgeId: "e1", state: "confirmed", peer: peer("net", "Interac network") }] },
      { type: "related_to", items: [{ edgeId: "e2", state: "candidate", peer: peer("fraud", "Fraud check") }] },
    ],
  },
};
export const Empty: Story = { args: { groups: [] } };
export const LongNames: Story = {
  args: {
    groups: [{ type: "depends_on", items: [{ edgeId: "e1", state: "confirmed", peer: peer("n", "A very long concept name that must wrap rather than scroll the page sideways") }] }],
  },
  decorators: [(Story) => <div style={{ width: 340 }}><Story /></div>],
};
