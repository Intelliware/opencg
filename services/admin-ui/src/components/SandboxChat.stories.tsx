import type { Meta, StoryObj } from "@storybook/react";

import { MODELS, MODELS_ONE_UNAVAILABLE, ONE_MODEL } from "./fixtures-sandbox";
import { SandboxChat } from "./SandboxChat";

const meta: Meta<typeof SandboxChat> = { title: "Admin/SandboxChat", component: SandboxChat, args: { initialModels: MODELS } };
export default meta;
type Story = StoryObj<typeof SandboxChat>;

/** The first visit: three example questions. Asking needs the pipeline, so the stream states are in SandboxStates. */
export const FirstVisit: Story = {};
/** One model: the composer shows its label as text. */
export const OneModel: Story = { args: { initialModels: ONE_MODEL } };
/** One configured model is unavailable and cannot be chosen. */
export const OneModelUnavailable: Story = { args: { initialModels: MODELS_ONE_UNAVAILABLE } };
