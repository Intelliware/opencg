import type { Meta, StoryObj } from "@storybook/react";
import { McpClientTabs } from "./McpClientTabs";
import type { ConnectSettings } from "@/lib/mcp-clients";

const publicOidc: ConnectSettings = { endpoint: "https://mcp.example.com/mcp", mode: "oidc", environment: "production" };
const localOpen: ConnectSettings = { endpoint: "http://localhost:8181/mcp", mode: "none", environment: "dev" };

export default {
  title: "Connect/McpClientTabs",
  component: McpClientTabs,
  decorators: [(Story) => <div className="max-w-3xl"><Story /></div>],
  args: { settings: publicOidc, initialClient: "claude-code" },
} satisfies Meta<typeof McpClientTabs>;

type Story = StoryObj<typeof McpClientTabs>;

export const ClaudeCodeSignedIn: Story = {};
export const ClaudeCodeOpenMode: Story = { args: { settings: localOpen } };
export const ClaudeDesktop: Story = { args: { initialClient: "claude-desktop" } };
export const Cursor: Story = { args: { initialClient: "cursor" } };
export const VsCode: Story = { args: { initialClient: "vscode" } };
export const VsCodeOpenMode: Story = { args: { initialClient: "vscode", settings: localOpen } };
export const ClaudeAi: Story = { args: { initialClient: "claude-ai" } };
export const ClaudeAiUnreachable: Story = { args: { initialClient: "claude-ai", settings: { ...publicOidc, endpoint: "http://localhost:8181/mcp" } } };
export const ChatGpt: Story = { args: { initialClient: "chatgpt" } };
export const OtherClients: Story = { args: { initialClient: "other" } };
export const ClientIdFilled: Story = { args: { initialChoice: { clientId: "opencg-claude-code", port: "33418" } } };
export const NoEndpoint: Story = { args: { initialClient: "cursor", settings: { ...publicOidc, endpoint: null } } };
export const Phone: Story = {
  args: { initialClient: "claude-desktop" },
  parameters: { viewport: { defaultViewport: "mobile1" } },
  globals: { viewport: { value: "mobile1" } },
};
