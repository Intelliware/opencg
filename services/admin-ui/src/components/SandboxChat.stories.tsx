import type { Meta, StoryObj } from "@storybook/react";

import { SandboxChat } from "./SandboxChat";

const meta: Meta<typeof SandboxChat> = { title: "Admin/SandboxChat", component: SandboxChat };
export default meta;
type Story = StoryObj<typeof SandboxChat>;

/** The first visit: three example questions. Asking needs the pipeline, so the stream states are in SandboxStates. */
export const FirstVisit: Story = {};
