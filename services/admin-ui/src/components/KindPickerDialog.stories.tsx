import type { Meta, StoryObj } from "@storybook/react";

import { KindPickerDialog } from "./KindPickerDialog";
import { fixtureKinds } from "./ontology-kind-fixtures";

export default {
  title: "Ontology/KindPickerDialog",
  component: KindPickerDialog,
  args: {
    open: true,
    onOpenChange: () => {},
    onPick: () => {},
    kinds: fixtureKinds,
    title: "Change parent kind",
    description: "Choose the kind this one sits under.",
  },
  parameters: { layout: "fullscreen" },
} satisfies Meta<typeof KindPickerDialog>;
type Story = StoryObj<typeof KindPickerDialog>;

export const Default: Story = {};
export const ParentWithNone: Story = {
  args: { allowNone: true, noneLabel: "No parent", currentKindId: "rail", excludeKindId: "rail" },
};
export const AssignKind: Story = {
  args: { title: "Assign a kind", description: "Choose a kind for this concept.", allowNone: true, noneLabel: "No kind" },
};
export const NoKinds: Story = { args: { kinds: [] } };
