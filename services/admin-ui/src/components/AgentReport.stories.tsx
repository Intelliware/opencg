import type { Meta, StoryObj } from "@storybook/react";

import { AgentReport } from "./AgentReport";
import { AGENT_REPORT } from "./fixtures-agent";

const meta: Meta<typeof AgentReport> = { title: "Admin/AgentReport", component: AgentReport, args: { report: AGENT_REPORT, onCite: () => {} } };
export default meta;
type Story = StoryObj<typeof AgentReport>;

/** Partial, with a finding that cites an unknown label and markup that must show literally. */
export const Partial: Story = {};
export const Done: Story = { args: { report: { ...AGENT_REPORT, outcome: "done", gaps: [], next_actions: [], unknown_citations: [], findings: [AGENT_REPORT.findings[0]] } } };
export const CannotComplete: Story = {
  args: { report: { ...AGENT_REPORT, outcome: "cannot_complete", findings: [], citations: [], unknown_citations: [], gaps: [], next_actions: [], reason: "no report submitted", budget_reached: true } },
};
export const BudgetReached: Story = { args: { report: { ...AGENT_REPORT, budget_reached: true } } };
export const OrchestrationPlan: Story = { args: { known: new Set(["F1", "F2", "F4", "N1", "N2"]) } };
export const NoWorkItems: Story = { args: { report: { ...AGENT_REPORT, work_items: [], outcome: "cannot_complete" } } };

/** The report header names the model that planned the run. */
export const WithModelLabel: Story = { args: { modelLabel: "Qwen 3 14B (local)" } };
