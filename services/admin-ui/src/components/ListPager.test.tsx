import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { pageHref, pageOffset, parsePage } from "@/lib/paging";
import { ListPager } from "./ListPager";

const base = { path: "/graph", params: { tab: "candidates", type: "depends_on" }, noun: "candidate relationships" };

describe("paging", () => {
  it("turns ?page= into a 1-based page and an offset of 50 per page", () => {
    expect(parsePage(undefined)).toBe(1);
    expect(parsePage("0")).toBe(1);
    expect(parsePage("-3")).toBe(1);
    expect(parsePage("2.5")).toBe(1);
    expect(parsePage("abc")).toBe(1);
    expect(parsePage("3")).toBe(3);
    expect(pageOffset(1)).toBe(0);
    expect(pageOffset(2)).toBe(50);
    expect(pageOffset(3)).toBe(100);
  });

  it("keeps the other parameters on page links and drops page=1", () => {
    expect(pageHref("/graph", { tab: "concepts", search: "", page: "4" }, 2)).toBe("/graph?tab=concepts&page=2");
    expect(pageHref("/graph", { tab: "concepts", search: "ledger" }, 1)).toBe("/graph?tab=concepts&search=ledger");
  });
});

describe("ListPager", () => {
  it("shows the range and disables Previous on the first page", () => {
    render(<ListPager {...base} page={1} count={50} hasMore />);
    expect(screen.getByText("Showing 1–50")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Next" })).toHaveAttribute("href", "/graph?tab=candidates&type=depends_on&page=2");
  });

  it("links both ways in the middle", () => {
    render(<ListPager {...base} page={2} count={50} hasMore />);
    expect(screen.getByText("Showing 51–100")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Previous" })).toHaveAttribute("href", "/graph?tab=candidates&type=depends_on");
    expect(screen.getByRole("link", { name: "Next" })).toHaveAttribute("href", "/graph?tab=candidates&type=depends_on&page=3");
  });

  it("disables Next when has_more is false", () => {
    render(<ListPager {...base} page={3} count={12} hasMore={false} />);
    expect(screen.getByText("Showing 101–112")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Previous" })).toBeInTheDocument();
  });

  it("says there are no more results past the end, with a link to page 1", () => {
    render(<ListPager {...base} page={9} count={0} hasMore={false} />);
    expect(screen.getByText(/No more results/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the first page" })).toHaveAttribute("href", "/graph?tab=candidates&type=depends_on");
  });

  it("renders nothing for a single page", () => {
    const { container } = render(<ListPager {...base} page={1} count={7} hasMore={false} />);
    expect(container).toBeEmptyDOMElement();
  });
});
