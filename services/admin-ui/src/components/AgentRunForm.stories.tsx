import type { Meta, StoryObj } from "@storybook/react";

import { AgentRunForm, AGENT_EXAMPLES, DEFAULT_AGENTS } from "./AgentRunForm";
import { MODELS, MODELS_ONE_UNAVAILABLE, ONE_MODEL } from "./fixtures-sandbox";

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
/** The list as the user edits it: one example removed, a new agent half filled in. */
export const EditingAgents: Story = {
  args: { agents: [DEFAULT_AGENTS[0], DEFAULT_AGENTS[2], { name: "kyc-agent", description: "" }] },
};
export const NoAgents: Story = { args: { agents: [] } };
export const AtTheLimit: Story = {
  args: { agents: Array.from({ length: 20 }, (_, i) => ({ name: `agent-${i + 1}`, description: "Does one thing." })) },
};
/** The shared model picker: several models, one, one unavailable, and while running. */
export const WithModels: Story = { args: { models: MODELS, modelId: "gemma_cloud", onModelChange: () => {} } };
export const OneModel: Story = { args: { models: ONE_MODEL, modelId: "gemma_cloud" } };
export const OneModelUnavailable: Story = { args: { models: MODELS_ONE_UNAVAILABLE, modelId: "gemma_cloud", onModelChange: () => {} } };
export const RunningWithModels: Story = { args: { models: MODELS, modelId: "qwen_local", running: true, goal: AGENT_EXAMPLES[0].goal } };
