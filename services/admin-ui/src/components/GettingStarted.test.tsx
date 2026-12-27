import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: ReactNode; className?: string }) => (
    <a href={href} className={className}>{children}</a>
  ),
}));

import { gettingStartedSteps } from "@/lib/overview-stats";

import { GettingStarted } from "./GettingStarted";

describe("GettingStarted", () => {
  it("shows both steps with their links on a fresh stack", () => {
    render(<GettingStarted steps={gettingStartedSteps(0, 0)} />);
    expect(screen.getByRole("heading", { level: 2, name: "Get started" })).toBeInTheDocument();
    expect(screen.getAllByText("Not done")).toHaveLength(2);
    expect(screen.getByRole("link", { name: /Run an ingestion/ })).toHaveAttribute("href", "/ingestion#run-now");
    expect(screen.getByRole("link", { name: /Connect a tool/ })).toHaveAttribute("href", "/help#connect");
  });

  it("drops the link of a done step", () => {
    render(<GettingStarted steps={gettingStartedSteps(10, 0)} />);
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Run an ingestion/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Connect a tool/ })).toBeInTheDocument();
  });

  it("says a step couldn't be checked instead of not done", () => {
    render(<GettingStarted steps={gettingStartedSteps(10, null)} />);
    expect(screen.getByText("Couldn't check")).toBeInTheDocument();
    expect(screen.queryAllByText("Not done")).toHaveLength(0);
  });

  it("never mentions make", () => {
    const { container } = render(<GettingStarted steps={gettingStartedSteps(0, 0)} />);
    expect(container.textContent).not.toMatch(/make /);
  });
});
