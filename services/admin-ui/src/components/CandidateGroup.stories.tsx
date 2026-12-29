import type { Meta, StoryObj } from "@storybook/react";
import { CandidateGroup } from "./CandidateGroup";

const rows = (
  <>
    <li className="py-2 text-sm">Transaction Monitoring Threshold Tuning depends on AML/ATF Policy</li>
    <li className="py-2 text-sm">Customer Risk Rating is part of KYC Programme</li>
  </>
);

export default {
  title: "Graph/CandidateGroup",
  component: CandidateGroup,
  args: {
    documentId: "d-aml",
    title: "AML Programme Manual",
    count: 14,
    rowCount: 2,
    selectedCount: 0,
    onSelectAll: () => {},
    children: rows,
  },
} satisfies Meta<typeof CandidateGroup>;

type Story = StoryObj<typeof CandidateGroup>;

export const Default: Story = {};
export const Continued: Story = { args: { continued: true } };
export const SomeSelected: Story = { args: { selectedCount: 1 } };
export const AllSelected: Story = { args: { selectedCount: 2 } };
export const Untitled: Story = { args: { title: null, count: 1 } };
export const Reader: Story = { args: { onSelectAll: undefined } };
