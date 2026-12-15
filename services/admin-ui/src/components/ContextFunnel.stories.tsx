import type { Meta, StoryObj } from "@storybook/react";

import { ContextFunnel } from "./ContextFunnel";
import { ADMIN_FUNNEL, READER_FUNNEL } from "./fixtures-sandbox";

const meta: Meta<typeof ContextFunnel> = { title: "Admin/ContextFunnel", component: ContextFunnel, args: { funnel: READER_FUNNEL } };
export default meta;
type Story = StoryObj<typeof ContextFunnel>;

/** A reader's trace has no entitlement step. */
export const Reader: Story = {};
/** An admin's trace adds how many candidates the caller couldn't read. */
export const Admin: Story = { args: { funnel: ADMIN_FUNNEL } };
export const NothingCut: Story = {
  args: { funnel: { ...READER_FUNNEL, superseded_removed: 0, beyond_top_k: 0, budget_cut: 0, budget_cut_titles: [], fused: 5 } },
};
