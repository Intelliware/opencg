import type { Meta, StoryObj } from "@storybook/react";

import { RetryButton } from "./RetryButton";

const meta: Meta<typeof RetryButton> = {
  title: "Admin/RetryButton",
  component: RetryButton,
};
export default meta;

type Story = StoryObj<typeof RetryButton>;

export const Default: Story = {};

export const Small: Story = { args: { size: "sm" } };
