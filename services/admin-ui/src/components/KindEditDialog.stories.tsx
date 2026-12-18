import type { Meta, StoryObj } from "@storybook/react";

import { KindEditDialog } from "./KindEditDialog";

export default {
  title: "Ontology/KindEditDialog",
  component: KindEditDialog,
  args: {
    open: true,
    onOpenChange: () => {},
    onSubmit: async () => ({ ok: true as const }),
    kind: { name: "Payment rail", definition: "A network over which money moves between institutions." },
  },
  parameters: { layout: "fullscreen" },
} satisfies Meta<typeof KindEditDialog>;
type Story = StoryObj<typeof KindEditDialog>;

export const Rename: Story = { args: { mode: "rename" } };
export const Definition: Story = { args: { mode: "definition" } };
export const LongName: Story = {
  args: { mode: "rename", kind: { name: "Interbank real-time gross settlement and clearing infrastructure kind", definition: null } },
};
export const SaveFails: Story = {
  args: { mode: "rename", onSubmit: async () => ({ ok: false as const, message: "That name is already used by another kind." }) },
};
