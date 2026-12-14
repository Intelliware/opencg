import type { Meta, StoryObj } from "@storybook/react";
import { QualityBadge } from "./QualityBadge";

const meta: Meta<typeof QualityBadge> = {
  title: "Admin/QualityBadge",
  component: QualityBadge,
};
export default meta;

type Story = StoryObj<typeof QualityBadge>;

export const Rated: Story = { args: { score: 4.2, count: 5 } };

export const Low: Story = { args: { score: 1.8, count: 4 } };

export const Provisional: Story = { args: { score: 3.5, count: 2 } };

/** Renders nothing: an unrated document has no badge. */
export const Unrated: Story = { args: { score: null, count: 0 } };
