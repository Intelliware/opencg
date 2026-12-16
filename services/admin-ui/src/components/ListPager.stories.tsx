import type { Meta, StoryObj } from "@storybook/react";
import { ListPager } from "./ListPager";

export default {
  title: "Graph/ListPager",
  component: ListPager,
  args: { path: "/graph", params: { tab: "candidates" }, noun: "candidate relationships" },
} satisfies Meta<typeof ListPager>;

type Story = StoryObj<typeof ListPager>;

export const First: Story = { args: { page: 1, count: 50, hasMore: true } };
export const Middle: Story = { args: { page: 2, count: 50, hasMore: true } };
export const Last: Story = { args: { page: 4, count: 23, hasMore: false } };
export const PastTheEnd: Story = { args: { page: 9, count: 0, hasMore: false } };
