import type { Meta, StoryObj } from "@storybook/react";

import { MODELS, MODELS_ONE_UNAVAILABLE, ONE_MODEL } from "./fixtures-sandbox";
import { ModelPicker } from "./ModelPicker";

const meta: Meta<typeof ModelPicker> = {
  title: "Admin/ModelPicker",
  component: ModelPicker,
  args: { models: MODELS, value: "gemma_cloud", onChange: () => {} },
};
export default meta;
type Story = StoryObj<typeof ModelPicker>;

export const Several: Story = {};
export const SecondChosen: Story = { args: { value: "qwen_local" } };
/** One model is shown as text, not a select. */
export const One: Story = { args: { models: ONE_MODEL } };
/** The unavailable option is disabled, with its reason in the text. */
export const OneUnavailable: Story = { args: { models: MODELS_ONE_UNAVAILABLE } };
export const NoneAvailable: Story = {
  args: { models: MODELS_ONE_UNAVAILABLE.map((m) => ({ ...m, available: false, unavailable_reason: "not_configured" as const })), value: null },
};
export const Disabled: Story = { args: { disabled: true } };
