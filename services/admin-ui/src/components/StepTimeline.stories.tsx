import type { Meta, StoryObj } from "@storybook/react";

import { agentView } from "@/lib/agent";
import { AGENT_EVENTS } from "./fixtures-agent";
import { StepTimeline } from "./StepTimeline";

const view = agentView(AGENT_EVENTS);

const meta: Meta<typeof StepTimeline> = { title: "Admin/StepTimeline", component: StepTimeline, args: { plans: view.plans, steps: view.steps } };
export default meta;
type Story = StoryObj<typeof StepTimeline>;

/** Two plan revisions, a step with no intent, a repeat, a dead end and an over-budget call. */
export const FullRun: Story = {};
export const PlanOnly: Story = { args: { steps: [] } };
export const Empty: Story = { args: { plans: [], steps: [] } };
