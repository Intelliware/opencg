import type { Meta, StoryObj } from "@storybook/react";
import { PolicyUnavailable } from "./PolicyUnavailable";

const meta: Meta<typeof PolicyUnavailable> = {
  title: "Admin/PolicyUnavailable",
  component: PolicyUnavailable,
};
export default meta;

type Story = StoryObj<typeof PolicyUnavailable>;

export const Default: Story = {};
