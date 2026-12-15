import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { InstallButton } from "./InstallButton";

describe("InstallButton", () => {
  it("is a link to the client's own scheme, in the same tab", () => {
    render(<InstallButton href="vscode:mcp/install?x" label="Install in VS Code" />);
    const link = screen.getByRole("link", { name: "Install in VS Code" });
    expect(link).toHaveAttribute("href", "vscode:mcp/install?x");
    expect(link).not.toHaveAttribute("target");
  });

  it("opens a web page in a new tab and says so", () => {
    render(<InstallButton href="https://claude.ai/x" label="Add to Claude" />);
    expect(screen.getByRole("link", { name: /Add to Claude \(opens in a new tab\)/ })).toHaveAttribute("target", "_blank");
  });

  it("stays focusable when disabled and announces why", () => {
    render(<InstallButton href="https://claude.ai/x" label="Add to Claude" disabledReason="The address isn't HTTPS." />);
    const button = screen.getByRole("button", { name: "Add to Claude" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAccessibleDescription("The address isn't HTTPS.");
    expect(fireEvent.click(button)).toBe(false);
    expect(screen.queryByRole("link")).toBeNull();
  });
});
