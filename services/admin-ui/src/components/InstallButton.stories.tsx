import type { Meta, StoryObj } from "@storybook/react";
import { InstallButton } from "./InstallButton";

export default {
  title: "Connect/InstallButton",
  component: InstallButton,
} satisfies Meta<typeof InstallButton>;

type Story = StoryObj<typeof InstallButton>;

export const Scheme: Story = { args: { label: "Install in VS Code", href: "vscode:mcp/install?%7B%7D" } };
export const WebPage: Story = { args: { label: "Add to Claude", href: "https://claude.ai/customize/connectors" } };
export const Outline: Story = { args: { label: "Install in VS Code Insiders", href: "vscode-insiders:mcp/install?%7B%7D", variant: "outline" } };
export const NoEndpoint: Story = {
  args: { label: "Add to Cursor", href: "#", disabledReason: "Set OPENCG__MCP__PUBLIC_URL first, so the button knows where openCG is." },
};
export const NotPublic: Story = {
  args: { label: "Add to Claude", href: "#", disabledReason: "The address is local or private, so the internet can't reach it." },
};
