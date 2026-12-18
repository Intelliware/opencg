import type { Meta, StoryObj } from "@storybook/react";

import { ConceptNameLink } from "./ConceptNameLink";

export default {
  title: "Ontology/ConceptNameLink",
  component: ConceptNameLink,
} satisfies Meta<typeof ConceptNameLink>;
type Story = StoryObj<typeof ConceptNameLink>;

export const Default: Story = { args: { conceptId: "interac", children: "Interac e-Transfer" } };
export const LongName: Story = {
  args: { conceptId: "long", children: "A very long concept name that has to wrap rather than widen the page at phone width" },
  decorators: [(Story) => <div style={{ width: 240 }}><Story /></div>],
};
