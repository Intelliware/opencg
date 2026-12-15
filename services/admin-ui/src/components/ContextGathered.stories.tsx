import type { Meta, StoryObj } from "@storybook/react";

import { agentView, contextUse, gatheredContext } from "@/lib/agent";
import { ContextGathered } from "./ContextGathered";
import { AGENT_EVENTS, AGENT_REPORT } from "./fixtures-agent";

const view = agentView(AGENT_EVENTS);

const meta: Meta<typeof ContextGathered> = {
  title: "Admin/ContextGathered",
  component: ContextGathered,
  args: {
    groups: gatheredContext(view),
    use: contextUse(AGENT_REPORT),
    explanations: view.explanations,
    allNodes: view.graph?.nodes ?? [],
  },
};
export default meta;
type Story = StoryObj<typeof ContextGathered>;

/** F3 is retrieved and then used by nothing, so it is marked "Not used in the plan". */
export const WithUnusedContext: Story = {};
export const Highlighted: Story = { args: { highlighted: "F4" } };
/** Before the agent has submitted a plan, nothing is called unused yet. */
export const BeforeThePlan: Story = { args: { use: new Map(), planned: false } };
export const Empty: Story = { args: { groups: [] } };
