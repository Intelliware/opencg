import { render, screen } from "@testing-library/react";
import { BarChart } from "@tremor/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));

import { BreakdownCard } from "./BreakdownCard";

const data = [{ day: "Mon", a: 1, b: 2 }];
const chart = (categories: string[]) => (
  <BarChart data={data} index="day" categories={categories} colors={["chart-1", "chart-3"]} className="h-24" showLegend />
);

describe("BreakdownCard", () => {
  it("draws its own list legend for more than one series and never Tremor's", () => {
    const { container } = render(
      <BreakdownCard
        title="Activity"
        series={[{ name: "queries", color: "chart-1" }, { name: "errors", color: "chart-3" }]}
      >
        {chart(["a", "b"])}
      </BreakdownCard>,
    );
    expect(screen.getByRole("list")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["queries", "errors"]);
    expect(container.querySelector(".tremor-Legend-root")).toBeNull();
  });

  it("draws no legend for one series, even when the chart asks for Tremor's", () => {
    const { container } = render(
      <BreakdownCard title="Activity" series={[{ name: "queries", color: "chart-1" }]}>
        {chart(["a"])}
      </BreakdownCard>,
    );
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
    expect(container.querySelector(".tremor-Legend-root")).toBeNull();
  });

  it("holds the chart's summary sentence as visually hidden text", () => {
    render(
      <BreakdownCard title="Activity" summary="87 queries in the last 14 days; the busiest day was 4 December with 21.">
        {chart(["a"])}
      </BreakdownCard>,
    );
    const summary = screen.getByText(/87 queries in the last 14 days/);
    expect(summary).toHaveClass("sr-only");
  });

  it("shows a named error instead of the chart", () => {
    render(<BreakdownCard title="Activity" error="The pipeline answered with an error.">{chart(["a"])}</BreakdownCard>);
    expect(screen.getByText("The pipeline answered with an error.")).toBeInTheDocument();
  });
});
