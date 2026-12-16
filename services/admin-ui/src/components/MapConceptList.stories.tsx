import type { Meta, StoryObj } from "@storybook/react";
import { MapConceptList } from "./MapConceptList";

const concepts = [
  { id: "c-catalogue", name: "Catalogue", state: "confirmed", connections: 6 },
  { id: "c-ledger", name: "Ledger", state: "confirmed", connections: 3 },
  { id: "c-payments", name: "Payments API", state: "candidate", connections: 3 },
  { id: "c-settlement", name: "Cross-border settlement and exception handling", state: "candidate", connections: 1 },
];

export default {
  title: "Graph/MapConceptList",
  component: MapConceptList,
  args: { concepts, currentId: "c-catalogue", onSelect: () => {}, className: "max-h-80" },
} satisfies Meta<typeof MapConceptList>;

type Story = StoryObj<typeof MapConceptList>;

export const Default: Story = {};
export const NothingFocused: Story = { args: { currentId: null } };
export const Empty: Story = { args: { concepts: [] } };
export const Phone360: Story = {
  decorators: [(Story) => <div style={{ width: 360 }}><Story /></div>],
};
