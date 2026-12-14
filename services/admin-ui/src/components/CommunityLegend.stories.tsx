import type { Meta, StoryObj } from "@storybook/react";
import { CommunityLegend } from "./CommunityLegend";

const communities = [
  { id: "k-payments", label: "Payments and settlement", size: 14 },
  { id: "k-identity", label: "Identity and access", size: 9 },
  { id: "k-ledger", label: "Ledger", size: 6 },
];

export default {
  title: "Graph/CommunityLegend",
  component: CommunityLegend,
  args: { communities, activeId: null, onSelect: () => {} },
} satisfies Meta<typeof CommunityLegend>;

type Story = StoryObj<typeof CommunityLegend>;

export const Default: Story = {};
export const Highlighted: Story = { args: { activeId: "k-identity" } };
export const LongLabel: Story = {
  args: {
    communities: [{ id: "k-long", label: "Cross-border payment reconciliation and exception handling", size: 31 }],
  },
};
export const Empty: Story = { args: { communities: [] } };
