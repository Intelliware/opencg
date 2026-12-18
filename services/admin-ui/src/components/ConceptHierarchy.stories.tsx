import type { Meta, StoryObj } from "@storybook/react";

import type { HierarchyItem } from "@/lib/ontology";

import { ConceptHierarchy } from "./ConceptHierarchy";

const item = (id: string, name: string, state: HierarchyItem["state"] = "confirmed"): HierarchyItem => ({
  edgeId: `e-${id}`, state,
  peer: { concept_id: id, tenant: "default", name, state: "confirmed", aliases: [], updated_at: "2026-12-01T00:00:00Z" },
});

export default { title: "Ontology/ConceptHierarchy", component: ConceptHierarchy } satisfies Meta<typeof ConceptHierarchy>;
type Story = StoryObj<typeof ConceptHierarchy>;

export const Default: Story = {
  args: {
    broader: [item("rt", "Real-time payment")],
    narrower: [item("req", "Request money"), item("auto", "Autodeposit", "candidate")],
  },
};
export const Empty: Story = { args: { broader: [], narrower: [] } };
/** The vocabulary has no `broader` type, so nothing renders. */
export const NoBroaderType: Story = { args: { broader: [], narrower: [], hasBroaderType: false } };
export const LongNames: Story = {
  args: {
    broader: [item("a", "A real-time retail payment system operated under the national payments act")],
    narrower: [item("b", "Autodeposit registration and recipient verification workflow for business accounts")],
  },
  decorators: [(Story) => <div style={{ width: 340 }}><Story /></div>],
};
