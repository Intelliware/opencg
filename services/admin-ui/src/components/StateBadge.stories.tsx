import type { Meta, StoryObj } from "@storybook/react";
import { StateBadge } from "./StateBadge";

export default {
  title: "Graph/StateBadge",
  component: StateBadge,
  args: { state: "confirmed" },
} satisfies Meta<typeof StateBadge>;

type Story = StoryObj<typeof StateBadge>;

export const Confirmed: Story = {};
export const Candidate: Story = { args: { state: "candidate" } };
export const Tombstoned: Story = { args: { state: "tombstoned" } };
