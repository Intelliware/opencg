import type { Meta, StoryObj } from "@storybook/react";

import { CandidateAliasRow } from "./CandidateAliasRow";

export default {
  title: "Ontology/CandidateAliasRow",
  component: CandidateAliasRow,
  args: { onPromote: () => {}, onReject: () => {} },
  decorators: [(Story) => <div style={{ width: 380 }}><Story /></div>],
} satisfies Meta<typeof CandidateAliasRow>;
type Story = StoryObj<typeof CandidateAliasRow>;

export const Default: Story = { args: { alias: { label_id: "l1", value: "Settlement network" } } };
export const Busy: Story = { args: { alias: { label_id: "l1", value: "Settlement network" }, busy: true } };
export const LongValue: Story = {
  args: { alias: { label_id: "l2", value: "Interbank real-time gross settlement and clearing infrastructure for high-value payments" } },
};
