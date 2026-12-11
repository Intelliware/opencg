import type { Meta, StoryObj } from "@storybook/react";
import { ConfirmDialog } from "./ConfirmDialog";

const meta: Meta<typeof ConfirmDialog> = {
  title: "Admin/ConfirmDialog",
  component: ConfirmDialog,
  args: {
    open: true,
    onOpenChange: () => {},
    onConfirm: () => {},
    title: "Tombstone this entity?",
    description: "It will be excluded from future retrievals. You can't undo this from the admin UI.",
    confirmLabel: "Tombstone",
  },
};
export default meta;

type Story = StoryObj<typeof ConfirmDialog>;

export const Plain: Story = {};
export const WithReason: Story = {
  args: {
    title: "Delete this relationship?",
    description: "It is tombstoned and leaves the candidate queue. You can't undo this from the admin UI.",
    confirmLabel: "Delete",
    reason: { defaultValue: "admin review" },
  },
};
export const Busy: Story = { args: { ...WithReason.args, busy: true } };
export const PlainDark: Story = { globals: { theme: "dark" } };
export const WithReasonDark: Story = { args: WithReason.args, globals: { theme: "dark" } };
export const BusyDark: Story = { args: Busy.args, globals: { theme: "dark" } };
