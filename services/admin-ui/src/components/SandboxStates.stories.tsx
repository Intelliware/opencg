import type { Meta, StoryObj } from "@storybook/react";

import { SandboxStates } from "./SandboxStates";

const meta: Meta<typeof SandboxStates> = { title: "Admin/SandboxStates", component: SandboxStates };
export default meta;
type Story = StoryObj<typeof SandboxStates>;

export const Empty: Story = { args: { kind: "empty" } };
export const NotConfigured: Story = { args: { kind: "not_configured" } };
export const RateLimited: Story = { args: { kind: "rate_limited", retryAfterSeconds: 1260 } };
export const AgentRateLimited: Story = { args: { kind: "rate_limited", retryAfterSeconds: 600, subject: "run" } };
export const AgentBusy: Story = { args: { kind: "busy", subject: "run" } };
export const Busy: Story = { args: { kind: "busy" } };
export const ProviderError: Story = { args: { kind: "provider_error", message: "The chat provider timed out after 60 seconds." } };
