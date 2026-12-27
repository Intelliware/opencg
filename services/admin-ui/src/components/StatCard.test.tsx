import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));

import { StatCard } from "./StatCard";

describe("StatCard", () => {
  it("shows the value and caption inside a linked card", () => {
    render(<StatCard label="Queries, last 7 days" value="200+" href="/queries" caption="More than the overview reads" />);
    expect(screen.getByRole("link", { name: "Queries, last 7 days" })).toHaveAttribute("href", "/queries");
    expect(screen.getByText("200+")).toBeInTheDocument();
    expect(screen.getByText("More than the overview reads")).toBeInTheDocument();
  });

  it("shows the named failure instead of a number", () => {
    render(<StatCard label="Connectors" value={0} error="Ingestion didn't answer." />);
    expect(screen.getByText("Ingestion didn't answer.")).toBeInTheDocument();
    expect(screen.queryByText("0")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("shows a loading state without a number", () => {
    render(<StatCard label="Entities" value={0} loading />);
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByText("0")).not.toBeInTheDocument();
  });
});
