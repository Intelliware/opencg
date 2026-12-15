import type { Meta, StoryObj } from "@storybook/react";
import { CodeSnippet } from "./CodeSnippet";

export default {
  title: "Connect/CodeSnippet",
  component: CodeSnippet,
  decorators: [(Story) => <div className="max-w-xl"><Story /></div>],
} satisfies Meta<typeof CodeSnippet>;

type Story = StoryObj<typeof CodeSnippet>;

export const Short: Story = { args: { label: "Claude Code command", code: "claude mcp add --transport http opencg https://mcp.example.com/mcp" } };
export const Long: Story = {
  args: {
    label: "Claude Desktop configuration",
    code: JSON.stringify(
      {
        mcpServers: {
          opencg: {
            command: "npx",
            args: ["-y", "mcp-remote", "https://mcp.example.com/mcp", "33418", "--transport", "http-only", "--static-oauth-client-info", '{"client_id":"opencg-claude-desktop"}'],
          },
        },
      },
      null,
      2,
    ),
  },
};
