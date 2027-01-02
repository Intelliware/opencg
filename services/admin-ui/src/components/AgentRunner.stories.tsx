import type { Meta, StoryObj } from "@storybook/react";

import { AgentRunner } from "./AgentRunner";
import { AGENT_EVENTS } from "./fixtures-agent";
import { MODELS } from "./fixtures-sandbox";

const meta: Meta<typeof AgentRunner> = { title: "Admin/AgentRunner", component: AgentRunner, args: { initialModels: MODELS } };
export default meta;
type Story = StoryObj<typeof AgentRunner>;

/** The first visit: the form and three example goals. Running needs the pipeline. */
export const FirstVisit: Story = {};
/** A finished orchestration run: context gathered, simulated actions and the plan. */
export const FinishedRun: Story = { args: { initialEvents: AGENT_EVENTS, initialStatus: "done" } };
/** A run cut off by its tool-call budget still shows the plan the agent submitted. */
export const BudgetReached: Story = { args: { initialEvents: AGENT_EVENTS, initialStatus: "done" } };
/** Stopped by the user after the first steps. */
export const StoppedByUser: Story = { args: { initialEvents: AGENT_EVENTS.slice(0, 5), initialStatus: "stopped" } };
