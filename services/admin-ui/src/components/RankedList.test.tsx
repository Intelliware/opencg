import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));

import { RankedList } from "./RankedList";

describe("RankedList", () => {
  it("shows rows with links, the caption and the 'and N more' line", () => {
    render(
      <RankedList
        title="Entities by source"
        href="/entities"
        caption="Entities you can see"
        items={[{ label: "git", value: 7573, href: "/entities?source=git" }]}
        more="and 2 more sources"
      />,
    );
    expect(screen.getByRole("link", { name: "git" })).toHaveAttribute("href", "/entities?source=git");
    expect(screen.getByText("7,573")).toBeInTheDocument();
    expect(screen.getByText("Entities you can see")).toBeInTheDocument();
    expect(screen.getByText("and 2 more sources")).toBeInTheDocument();
  });

  it("shows the empty message, a loading state and a named error", () => {
    const { rerender } = render(<RankedList title="S" items={[]} emptyMessage="Nothing ingested yet" />);
    expect(screen.getByText("Nothing ingested yet")).toBeInTheDocument();
    rerender(<RankedList title="S" items={[]} loading />);
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    rerender(<RankedList title="S" items={[]} error="The pipeline answered with an error." />);
    expect(screen.getByText("The pipeline answered with an error.")).toBeInTheDocument();
    expect(screen.queryByText("Nothing ingested yet")).not.toBeInTheDocument();
  });
});
