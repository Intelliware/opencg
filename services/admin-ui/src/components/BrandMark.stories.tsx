import type { Meta, StoryObj } from "@storybook/react";

import { BrandMark } from "./BrandMark";

const meta: Meta<typeof BrandMark> = {
  title: "Admin/BrandMark",
  component: BrandMark,
};
export default meta;

type Story = StoryObj<typeof BrandMark>;

/** The sidebar header's size. The tile stays dark when the theme flips. */
export const Default: Story = {};

/** The phone top bar's size. */
export const Small: Story = {
  args: { size: 24 },
};

export const Large: Story = {
  args: { size: 64 },
};
