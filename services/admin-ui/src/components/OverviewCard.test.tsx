import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: ReactNode; className?: string }) => (
    <a href={href} className={className}>{children}</a>
  ),
}));

import { OverviewCard } from "./OverviewCard";

describe("OverviewCard", () => {
  it("makes its h2 title the link, named exactly the title", () => {
    render(
      <OverviewCard title="Entities" href="/entities" caption="Documents and their chunks" size="stat">
        <span>7,573</span>
      </OverviewCard>,
    );
    const link = screen.getByRole("link", { name: "Entities" });
    expect(link).toHaveAttribute("href", "/entities");
    expect(link.parentElement?.tagName).toBe("H2");
    expect(link.className).toContain("after:absolute");
    expect(screen.getByText("7,573")).toBeInTheDocument();
    expect(screen.getByText("Documents and their chunks")).toBeInTheDocument();
  });

  it("keeps the same height class in every state", () => {
    const heights = (["loaded", "loading", "empty", "error"] as const).map((state) => {
      const { container, unmount } = render(
        <OverviewCard title="T" size="panel" state={state} empty="none" error="failed">x</OverviewCard>,
      );
      const cls = (container.firstElementChild as HTMLElement).className;
      unmount();
      return cls.match(/\bh-\S+/)?.[0];
    });
    expect(new Set(heights)).toEqual(new Set(["h-80"]));
  });

  it("shows the matching content for each state", () => {
    const { rerender } = render(<OverviewCard title="T" size="stat" state="loading">body</OverviewCard>);
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByText("body")).not.toBeInTheDocument();
    rerender(<OverviewCard title="T" size="stat" state="empty" empty="Nothing yet">body</OverviewCard>);
    expect(screen.getByText("Nothing yet")).toBeInTheDocument();
    rerender(<OverviewCard title="T" size="stat" state="error" error={<p>Ingestion did not answer.</p>}>body</OverviewCard>);
    expect(screen.getByText("Ingestion did not answer.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "T" })).toBeInTheDocument();
  });

  it("renders a plain title without an href", () => {
    render(<OverviewCard title="Plain" size="stat">x</OverviewCard>);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
