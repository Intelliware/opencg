import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

let pathname = "/";
vi.mock("next/navigation", () => ({ usePathname: () => pathname }));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "system", setTheme: vi.fn() }) }));

import { Sidebar, type SidebarProps } from "./Sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";

const PAGES = ["Overview", "Graph", "Ontology", "Vectors", "Entities", "Queries", "Ingestion", "Connect", "Chat", "Agent"];

function show(props: SidebarProps = {}) {
  return render(
    <TooltipProvider>
      <Sidebar {...props} />
    </TooltipProvider>,
  );
}

const linkNames = () => screen.getAllByRole("link").map((link) => link.textContent?.trim());

describe("Sidebar navigation", () => {
  it("renders exactly the ten pages, in the order the spec fixes", () => {
    show();
    expect(linkNames()).toEqual(PAGES);
  });

  it("groups them under Explore, Operate and Test without adding a link", () => {
    show();
    expect(screen.getByRole("list", { name: "Explore" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Operate" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Test" })).toBeInTheDocument();
    expect(screen.getAllByRole("link")).toHaveLength(PAGES.length);
  });

  it.each([
    ["/entities", "Entities"],
    ["/entities/abc", "Entities"],
    ["/graph", "Graph"],
    ["/", "Overview"],
  ])("marks the item for %s as the current page", (path, active) => {
    pathname = path;
    show();
    for (const name of PAGES) {
      const link = screen.getByRole("link", { name });
      if (name === active) expect(link).toHaveAttribute("aria-current", "page");
      else expect(link).not.toHaveAttribute("aria-current");
    }
    pathname = "/";
  });

  it("keeps the page name as the accessible name in the rail", () => {
    show({ collapsed: true });
    expect(linkNames()).toEqual(PAGES);
  });
});

describe("Sidebar controls", () => {
  it("offers the palette, named the same whether or not it is a rail", () => {
    const { unmount } = show();
    expect(screen.getByRole("button", { name: "Search or jump to…" })).toBeInTheDocument();
    unmount();
    show({ collapsed: true });
    expect(screen.getByRole("button", { name: "Search or jump to…" })).toBeInTheDocument();
  });

  it("names the collapse control for what pressing it does", () => {
    const { unmount } = show({ onToggleCollapse: vi.fn() });
    expect(screen.getByRole("button", { name: "Collapse sidebar" })).toBeInTheDocument();
    unmount();
    show({ collapsed: true, onToggleCollapse: vi.fn() });
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();
  });

  it("hides the collapse control where collapsing does not apply", () => {
    show({ variant: "drawer" });
    expect(screen.queryByRole("button", { name: /sidebar/ })).toBeNull();
  });

  it("shows labels in the drawer whatever the collapse cookie said", () => {
    show({ variant: "drawer", collapsed: true });
    expect(screen.getByRole("link", { name: "Overview" }).textContent).toBe("Overview");
    expect(document.querySelector("aside")).toBeNull();
  });
});

describe("Sidebar footer", () => {
  it("shows no signed-in user in none mode", () => {
    show();
    expect(screen.getByRole("button", { name: "Local mode, not signed in" })).toBeInTheDocument();
    expect(screen.queryByText(/Signed in as/)).toBeNull();
  });

  it("names the user menu for the signed-in principal in oidc mode", () => {
    show({ user: { principal: "alice", roles: ["admin"] } });
    expect(screen.getByRole("button", { name: "Signed in as alice" })).toBeInTheDocument();
  });

  it("shows the signed-in caller's tenant", () => {
    show({ user: { principal: "dave", roles: ["admin"], tenant: "acme" } });
    expect(screen.getByText("admin · acme")).toBeInTheDocument();
  });
});

describe("Sidebar with the phone drawer open", () => {
  it("gives each sidebar its own group ids, so the drawer's lists name themselves", () => {
    render(
      <TooltipProvider>
        <Sidebar />
        <Sidebar variant="drawer" />
      </TooltipProvider>,
    );
    const ids = [...document.querySelectorAll("[id]")].map((element) => element.id);
    expect(new Set(ids).size).toBe(ids.length);

    const drawer = document.querySelector("aside + div") as HTMLElement;
    for (const list of drawer.querySelectorAll("ul[aria-labelledby]")) {
      const heading = document.getElementById(list.getAttribute("aria-labelledby")!);
      expect(drawer.contains(heading)).toBe(true);
    }
    expect(within(drawer).getByRole("list", { name: "Explore" })).toBeInTheDocument();
  });
});

describe("Sidebar on the rail", () => {
  it("keeps the product name for screen readers, since the mark has no alt text", () => {
    show({ collapsed: true });
    const name = screen.getByText("openCG");
    expect(name).toHaveClass("sr-only");
  });
});
