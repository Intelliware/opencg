import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { McpClientTabs } from "./McpClientTabs";
import type { ConnectSettings } from "@/lib/mcp-clients";

const local: ConnectSettings = { endpoint: "http://localhost:8181/mcp", mode: "oidc", environment: "dev" };
const fetchMock = vi.fn();

beforeEach(() => {
  window.history.replaceState(null, "", "/connect?client=claude-code");
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe("McpClientTabs", () => {
  it("switches tabs from the keyboard and keeps the client in the URL without new history", () => {
    render(<McpClientTabs settings={local} initialClient="claude-code" />);
    const length = window.history.length;
    const vscode = screen.getByRole("tab", { name: "VS Code" });
    fireEvent.mouseDown(vscode);
    fireEvent.click(vscode);
    vscode.focus();
    fireEvent.keyDown(vscode, { key: "Enter" });
    expect(screen.getByRole("tab", { name: "VS Code" })).toHaveAttribute("aria-selected", "true");
    expect(window.location.search).toBe("?client=vscode");
    expect(window.history.length).toBe(length);
  });

  it("keeps VS Code and Cursor installable on a local endpoint, but not claude.ai or ChatGPT", () => {
    render(<McpClientTabs settings={local} initialClient="vscode" />);
    const install = screen.getByRole("link", { name: "Install in VS Code" });
    expect(install.getAttribute("href")).toMatch(/^vscode:mcp\/install\?/);
    expect(install).not.toHaveAttribute("target");
  });

  it.each([
    ["claude-ai" as const, "Add to Claude"],
    ["chatgpt" as const, "Open ChatGPT Plugins"],
  ])("disables %s's button with the reason on a local endpoint", (client, label) => {
    render(<McpClientTabs settings={local} initialClient={client} />);
    const button = screen.getByRole("button", { name: label });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAccessibleDescription(/isn't HTTPS/);
  });

  it("rewrites every snippet from the client ID fields, in the browser only", () => {
    render(<McpClientTabs settings={local} initialClient="claude-code" />);
    // jsdom doesn't toggle <details> from its summary; open it as the browser would.
    const details = screen.getByText("My administrator gave me a client ID").closest("details")!;
    details.open = true;
    fireEvent(details, new Event("toggle"));
    fireEvent.change(screen.getByRole("textbox", { name: "Client ID" }), { target: { value: "opencg-claude-code" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Callback port" }), { target: { value: "33418" } });
    const snippet = screen.getByRole("region", { name: "Claude Code command" });
    expect(snippet).toHaveTextContent(
      "claude mcp add --transport http --client-id opencg-claude-code --callback-port 33418 opencg http://localhost:8181/mcp",
    );
    expect(screen.getByText("http://localhost:33418/callback")).toBeInTheDocument();
    expect(window.location.search).not.toContain("opencg-claude-code");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("gives ChatGPT the name and URL to copy", () => {
    render(<McpClientTabs settings={{ ...local, endpoint: "https://mcp.example.com/mcp" }} initialClient="chatgpt" />);
    const panel = screen.getByRole("tabpanel");
    expect(within(panel).getByRole("link", { name: /Open ChatGPT Plugins/ })).toHaveAttribute(
      "href",
      "https://chatgpt.com/plugins",
    );
    expect(within(panel).getByText("openCG")).toBeInTheDocument();
    expect(within(panel).getByText("https://mcp.example.com/mcp")).toBeInTheDocument();
  });

  it("disables every install button without an endpoint", () => {
    render(<McpClientTabs settings={{ ...local, endpoint: null }} initialClient="cursor" />);
    expect(screen.getByRole("button", { name: "Add to Cursor" })).toHaveAccessibleDescription(/OPENCG__MCP__PUBLIC_URL/);
  });
});
