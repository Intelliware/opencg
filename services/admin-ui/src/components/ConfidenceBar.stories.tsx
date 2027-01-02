import type { Meta, StoryObj } from "@storybook/react";
import { ConfidenceBar } from "./ConfidenceBar";

export default {
  title: "Graph/ConfidenceBar",
  component: ConfidenceBar,
  args: { value: 0.62 },
} satisfies Meta<typeof ConfidenceBar>;

type Story = StoryObj<typeof ConfidenceBar>;

export const Default: Story = {};
export const High: Story = { args: { value: 0.91 } };
export const Low: Story = { args: { value: 0.08 } };
