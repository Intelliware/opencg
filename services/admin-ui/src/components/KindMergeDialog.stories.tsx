import type { Meta, StoryObj } from "@storybook/react";

import { KindMergeDialog } from "./KindMergeDialog";
import { fixtureKinds } from "./ontology-kind-fixtures";

export default {
  title: "Ontology/KindMergeDialog",
  component: KindMergeDialog,
  args: {
    open: true,
    onOpenChange: () => {},
    onMerge: async () => ({ ok: true as const }),
    kind: { kind_id: "rail", name: "Payment rail" },
    kinds: fixtureKinds,
  },
  parameters: { layout: "fullscreen" },
} satisfies Meta<typeof KindMergeDialog>;
type Story = StoryObj<typeof KindMergeDialog>;

export const Default: Story = {};
export const MergeFails: Story = {
  args: { onMerge: async () => ({ ok: false as const, message: "The target kind can't be merged into." }) },
};
