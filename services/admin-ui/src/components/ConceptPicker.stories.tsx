import type { Meta, StoryObj } from "@storybook/react";
import { ConceptPicker } from "./ConceptPicker";

export default {
  title: "Graph/ConceptPicker",
  component: ConceptPicker,
  args: { open: true, onOpenChange: () => {}, into: { id: "ledger", name: "Ledger" }, onMerged: () => {} },
} satisfies Meta<typeof ConceptPicker>;

type Story = StoryObj<typeof ConceptPicker>;

export const Empty: Story = {};
export const OnePicked: Story = { args: { initialPicked: [{ id: "gl", name: "General ledger" }] } };
export const SeveralPicked: Story = {
  args: {
    initialPicked: [
      { id: "gl", name: "General ledger" },
      { id: "books", name: "Books of account" },
      { id: "nominal", name: "Nominal ledger" },
    ],
  },
};
