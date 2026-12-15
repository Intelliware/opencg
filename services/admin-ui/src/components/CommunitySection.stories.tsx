import type { Meta, StoryObj } from "@storybook/react";
import { CommunitySection } from "./CommunitySection";

export default {
  title: "Graph/CommunitySection",
  component: CommunitySection,
  args: { community: { id: "k-payments", label: "Payments and settlement", size: 14 }, onShow: () => {} },
} satisfies Meta<typeof CommunitySection>;

type Story = StoryObj<typeof CommunitySection>;

export const WithSummary: Story = {
  args: { summary: "Services that authorise, clear and settle card and transfer payments." },
};
export const NoSummary: Story = { args: { summary: null } };
export const NoCommunity: Story = { args: { community: null } };
