import type { Meta, StoryObj } from "@storybook/react";

import { AgentRunForm, AGENT_EXAMPLES } from "./AgentRunForm";

const meta: Meta<typeof AgentRunForm> = {
  title: "Admin/AgentRunForm",
  component: AgentRunForm,
  args: { goal: "", input: "", running: false, onGoalChange: () => {}, onInputChange: () => {}, onRun: () => {}, onStop: () => {} },
};
export default meta;
type Story = StoryObj<typeof AgentRunForm>;

export const Empty: Story = {};
export const Filled: Story = { args: { goal: AGENT_EXAMPLES[2].goal, input: AGENT_EXAMPLES[2].input } };
export const Running: Story = { args: { goal: AGENT_EXAMPLES[2].goal, input: AGENT_EXAMPLES[2].input, running: true } };
export const MarkupInInput: Story = { args: { goal: "Summarise this", input: "<img src=x onerror=alert(1)>" } };
