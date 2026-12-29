import type { Meta, StoryObj } from "@storybook/react";
import { EditTypeDialog } from "./EditTypeDialog";

const vocabulary = [
  { name: "depends_on", description: "The first concept needs the second to work.", directed: true },
  { name: "part_of", description: "The first concept is a component of the second.", directed: true },
  { name: "related_to", description: "The concepts are connected in a way no other type names.", directed: false },
  { name: "uses", description: "The first concept calls on the second.", directed: true },
];

export default {
  title: "Graph/EditTypeDialog",
  component: EditTypeDialog,
  args: {
    open: true,
    onOpenChange: () => {},
    edgeId: "e1",
    currentType: "depends_on",
    fromName: "Ledger",
    toName: "Catalogue",
    vocabulary,
  },
} satisfies Meta<typeof EditTypeDialog>;

type Story = StoryObj<typeof EditTypeDialog>;

export const Default: Story = {};
export const LongNames: Story = {
  args: { fromName: "Cross-border settlement reconciliation", toName: "General ledger posting rules" },
};
