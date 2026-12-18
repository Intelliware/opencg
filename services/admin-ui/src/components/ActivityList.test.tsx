import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  ),
}));

import { ActivityList, type ActivityItem } from "./ActivityList";

const item = (id: number, over: Partial<ActivityItem> = {}): ActivityItem => ({
  id: String(id),
  href: `/queries/${id}`,
  time: "2026-12-18T11:58:00Z",
  timeLabel: "2m ago",
  timeTitle: "18 Dec 2026, 11:58 UTC",
  lead: "alice",
  text: `A long query number ${id} that would wrap`,
  status: { tone: "success", label: "ok" },
  ...over,
});
const empty = { message: "No questions yet", href: "/help#connect", linkLabel: "Connect an AI tool" };

describe("ActivityList", () => {
  it("renders one-line rows with the full text in title, a time element and a labelled status", () => {
    render(<ActivityList title="Recent queries" href="/queries" items={[item(1)]} empty={empty} />);
    const row = screen.getByRole("listitem");
    expect(row.querySelector("time")).toHaveAttribute("datetime", "2026-12-18T11:58:00Z");
    expect(row.querySelector("time")).toHaveAttribute("title", "18 Dec 2026, 11:58 UTC");
    expect(within(row).getByText("2m ago")).toBeInTheDocument();
    expect(row.querySelector("a")).toHaveAttribute("title", "A long query number 1 that would wrap");
    expect(row.querySelector("a")).toHaveAttribute("href", "/queries/1");
    expect(within(row).getByText("ok")).toBeInTheDocument();
  });

  it("shows at most five rows", () => {
    render(<ActivityList title="R" items={Array.from({ length: 8 }, (_, i) => item(i))} empty={empty} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
  });

  it("renders run rows without a link", () => {
    render(
      <ActivityList
        title="Runs"
        items={[item(1, { href: undefined, lead: undefined, status: { tone: "danger", label: "failed" } })]}
        empty={empty}
      />,
    );
    expect(screen.getByRole("listitem").querySelector("a")).toBeNull();
    expect(screen.getByText("failed")).toBeInTheDocument();
  });

  it("shows the empty state with its link", () => {
    render(<ActivityList title="R" items={[]} empty={empty} />);
    expect(screen.getByRole("link", { name: "Connect an AI tool" })).toHaveAttribute("href", "/help#connect");
  });

  it("shows the View all link, a loading state and a named error", () => {
    const { rerender } = render(
      <ActivityList title="R" items={[item(1)]} empty={empty} viewAll={{ href: "/queries", label: "View all" }} />,
    );
    expect(screen.getByRole("link", { name: "View all" })).toHaveAttribute("href", "/queries");
    rerender(<ActivityList title="R" items={[]} empty={empty} loading />);
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    rerender(<ActivityList title="R" items={[]} empty={empty} error="Ingestion didn't answer." />);
    expect(screen.getByText("Ingestion didn't answer.")).toBeInTheDocument();
    expect(screen.queryByText("No questions yet.")).not.toBeInTheDocument();
  });
});
