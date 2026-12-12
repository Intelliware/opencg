import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CopyValue } from "./CopyValue";
import { EmptyState } from "./EmptyState";
import { ErrorState } from "./ErrorState";
import { OpenPaletteButton } from "./OpenPaletteButton";
import { PageHeader } from "./PageHeader";
import { PageSkeleton } from "./PageSkeleton";
import { ServiceStatus } from "./ServiceStatus";
import { ShellContext } from "@/lib/shell-context";

describe("PageHeader", () => {
  it("renders exactly one h1, with the description below it", () => {
    render(<PageHeader title="Entities" description="1 matching" />);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Entities");
    expect(screen.getByText("1 matching")).toBeInTheDocument();
  });

  it("shows where a detail page sits, with the current page marked and not linked", () => {
    render(
      <PageHeader title="Audit #7" breadcrumbs={[{ label: "Queries", href: "/queries" }, { label: "Audit #7" }]} />,
    );
    const trail = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(trail).getByRole("link", { name: "Queries" })).toHaveAttribute("href", "/queries");
    expect(within(trail).getByText("Audit #7")).toHaveAttribute("aria-current", "page");
    // The breadcrumb is not a heading: the title is a heading once.
    expect(screen.getAllByRole("heading", { name: "Audit #7" })).toHaveLength(1);
  });

  it("clamps a long title to two lines, always reserving two, with the full text on hover", () => {
    render(<PageHeader title="a very long title" titleText="a very long title" clampTitle />);
    const h1 = screen.getByRole("heading", { level: 1 });
    expect(h1).toHaveClass("line-clamp-2", "break-words", "min-h-16");
    expect(h1).toHaveAttribute("title", "a very long title");
  });

  it("is the same size whether clamped or not", () => {
    const { unmount } = render(<PageHeader title="Short" />);
    const plain = screen.getByRole("heading").className;
    unmount();
    render(<PageHeader title="Long" clampTitle />);
    for (const size of ["text-2xl", "leading-8"]) {
      expect(plain).toContain(size);
      expect(screen.getByRole("heading").className).toContain(size);
    }
  });
});

describe("PageSkeleton", () => {
  it("tells assistive technology the page is loading", () => {
    render(<PageSkeleton variant="table" />);
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(document.querySelector("[aria-busy=true]")).not.toBeNull();
  });

  it("announces once when a detail page shows two skeletons", () => {
    render(
      <>
        <PageSkeleton variant="header" parent={{ label: "Entities", href: "/entities" }} />
        <PageSkeleton variant="detail" announce={false} />
      </>,
    );
    expect(screen.getAllByText("Loading…").filter((el) => el.classList.contains("sr-only"))).toHaveLength(1);
    expect(document.querySelectorAll("[aria-live]")).toHaveLength(1);
  });

  it("keeps the detail header's parent crumb and reserves a two-line title", () => {
    render(<PageSkeleton variant="header" parent={{ label: "Entities", href: "/entities" }} />);
    expect(screen.getByRole("link", { name: "Entities" })).toHaveAttribute("href", "/entities");
    expect(document.querySelector(".min-h-16")).not.toBeNull();
  });
});

describe("ErrorState", () => {
  it("replaces the page, so its title is the h1", () => {
    render(<ErrorState title="Couldn't load this page" reference="abc123" />);
    expect(screen.getByRole("heading", { level: 1, name: "Couldn't load this page" })).toBeInTheDocument();
    expect(screen.getByText("abc123").tagName).toBe("CODE");
  });

  it("holds the reference's place until it exists", () => {
    const { container } = render(<ErrorState title="Couldn't load this page" reference={null} />);
    expect(container.textContent).toContain("Reference");
    expect(container.querySelector("code")).toBeNull();
  });

  it("shows no reference where there is nothing to quote", () => {
    const { container } = render(<ErrorState title="We couldn't find that page" />);
    expect(container.textContent).not.toContain("Reference");
  });
});

describe("EmptyState", () => {
  it("titles itself with an h2, under the page's h1", () => {
    render(<EmptyState title="No queries yet" description="d" />);
    expect(screen.getByRole("heading", { level: 2, name: "No queries yet" })).toBeInTheDocument();
  });
});

describe("ServiceStatus", () => {
  it("says each state in words, not only with a dot", () => {
    render(
      <ServiceStatus
        services={[
          { name: "Pipeline", role: "r", state: "answering" },
          { name: "Ingestion", role: "r", state: "not-answering" },
          { name: "Other", role: "r", state: "unknown" },
        ]}
      />,
    );
    const rows = screen.getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("PipelinerAnswering");
    expect(rows[1]).toHaveTextContent("Not answering");
    expect(rows[2]).toHaveTextContent("Unknown");
  });
});

describe("CopyValue", () => {
  it("copies the value and says so", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    render(<CopyValue value="http://localhost:8181/mcp" label="MCP endpoint" />);
    const button = screen.getByRole("button", { name: "Copy MCP endpoint" });
    await act(async () => fireEvent.click(button));
    expect(writeText).toHaveBeenCalledWith("http://localhost:8181/mcp");
    expect(screen.getByRole("button", { name: "Copied MCP endpoint" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("MCP endpoint copied");
  });
});

describe("OpenPaletteButton", () => {
  it("opens the shell's palette", () => {
    const openPalette = vi.fn();
    render(
      <ShellContext.Provider value={{ openPalette, openShortcuts: vi.fn() }}>
        <OpenPaletteButton />
      </ShellContext.Provider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Search or jump to…" }));
    expect(openPalette).toHaveBeenCalledOnce();
  });
});
