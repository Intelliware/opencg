import type { Meta, StoryObj } from "@storybook/react";

import { OwnerTextNotice } from "./OwnerTextNotice";

export default {
  title: "Ontology/OwnerTextNotice",
  component: OwnerTextNotice,
  decorators: [(Story) => <div style={{ width: 420 }}><Story /></div>],
} satisfies Meta<typeof OwnerTextNotice>;
type Story = StoryObj<typeof OwnerTextNotice>;

export const Concept: Story = { args: { field: "concept" } };
export const KindName: Story = { args: { field: "kind-name" } };
export const KindDefinition: Story = { args: { field: "kind-definition" } };
