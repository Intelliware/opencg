import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { EntityRow } from "./EntityRow";

const base = {
  entity_id: "e1",
  tenant: "default",
  source: "git",
  source_uri: "git://x/y",
  title: "y",
  classification: "internal",
  freshness_state: "fresh",
  updated_at: new Date("2026-06-11T12:00:00Z").toISOString(),
  tombstoned_at: null,
};

describe("EntityRow", () => {
  it("renders title, source, classification, freshness", () => {
    render(<EntityRow entity={base} />);
    expect(screen.getByText("y")).toBeInTheDocument();
    expect(screen.getByText("git")).toBeInTheDocument();
    expect(screen.getByText("internal")).toBeInTheDocument();
    expect(screen.getByText("fresh")).toBeInTheDocument();
  });

  it("falls back to source_uri when title is null", () => {
    render(<EntityRow entity={{ ...base, title: null }} />);
    expect(screen.getByText("git://x/y")).toBeInTheDocument();
  });

  it("renders the RIP marker for tombstoned entities", () => {
    render(<EntityRow entity={{ ...base, tombstoned_at: new Date().toISOString() }} />);
    expect(screen.getByText("RIP")).toBeInTheDocument();
  });

  it("shows the description on a muted line with the full text as a tooltip", () => {
    render(<EntityRow entity={{ ...base, description: "What this document is for." }} />);
    const line = screen.getByText("What this document is for.");
    expect(line).toHaveAttribute("title", "What this document is for.");
    expect(line).toHaveClass("text-muted-foreground", "truncate");
  });

  it("adds no line when the description is null", () => {
    const { container } = render(<EntityRow entity={{ ...base, description: null }} />);
    expect(container.querySelectorAll(".text-muted-foreground.truncate")).toHaveLength(0);
  });

  it("links to the detail page", () => {
    render(<EntityRow entity={base} />);
    expect(screen.getByRole("link")).toHaveAttribute("href", "/entities/e1");
  });

  it("shows the quality badge beside a rated document's title", () => {
    render(<EntityRow entity={{ ...base, quality_score: 4.2, quality_rating_count: 5 }} />);
    expect(screen.getByTestId("quality-badge")).toHaveTextContent("4.2");
  });

  it("shows no badge for an unrated document", () => {
    render(<EntityRow entity={base} />);
    expect(screen.queryByTestId("quality-badge")).not.toBeInTheDocument();
  });
});
