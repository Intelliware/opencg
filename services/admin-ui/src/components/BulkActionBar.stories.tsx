import type { Meta, StoryObj } from "@storybook/react";
import { BulkActionBar } from "./BulkActionBar";

export default {
  title: "Graph/BulkActionBar",
  component: BulkActionBar,
  args: { count: 8, onPromote: () => {}, onReject: () => {}, onClear: () => {} },
} satisfies Meta<typeof BulkActionBar>;

type Story = StoryObj<typeof BulkActionBar>;

export const Default: Story = {};
export const Busy: Story = { args: { busy: true } };
export const Phone360: Story = {
  decorators: [(Story) => <div style={{ width: 360 }}><Story /></div>],
};
