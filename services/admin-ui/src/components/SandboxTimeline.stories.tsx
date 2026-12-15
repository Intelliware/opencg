import type { Meta, StoryObj } from "@storybook/react";

import { EVENTS } from "./fixtures-sandbox";
import { SandboxTimeline } from "./SandboxTimeline";

const meta: Meta<typeof SandboxTimeline> = { title: "Admin/SandboxTimeline", component: SandboxTimeline, args: { events: EVENTS } };
export default meta;
type Story = StoryObj<typeof SandboxTimeline>;

export const ToolCallThenAnswer: Story = {};
export const ToolError: Story = {
  args: {
    events: [
      { event: "tool_call", data: { call_id: "t1", turn: 1, tool: "traverse_graph", arguments: null, raw_arguments: "{not json" } },
      { event: "tool_result", data: { call_id: "t1", tool: "traverse_graph", outcome: "error", error_code: "policy_unavailable", content: "The policy service is unavailable.", tokens: 8, fragments: [], audit_id: null, correlation_id: null, usage: null } },
    ],
  },
};
export const Empty: Story = { args: { events: [] } };
