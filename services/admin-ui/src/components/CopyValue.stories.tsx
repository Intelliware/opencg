import type { Meta, StoryObj } from "@storybook/react";

import { CopyValue } from "./CopyValue";

const meta: Meta<typeof CopyValue> = {
  title: "Admin/CopyValue",
  component: CopyValue,
};
export default meta;

type Story = StoryObj<typeof CopyValue>;

export const McpEndpoint: Story = { args: { value: "http://localhost:8181/mcp", label: "MCP endpoint" } };

/** A long value breaks rather than widening the page. */
export const LongValue: Story = {
  args: { value: "https://opencg.internal.example.com/deployments/production-east/mcp", label: "MCP endpoint" },
  decorators: [(Story) => <div className="w-72"><Story /></div>],
};
