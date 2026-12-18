import { fireEvent, render, screen } from "@testing-library/react";
import type { ConceptKind } from "@opencg/shared";
import { describe, expect, it } from "vitest";

import { kindTree } from "@/lib/ontology";

import { KindTree } from "./KindTree";

function kind(id: string, parent: string | null = null, state: ConceptKind["state"] = "confirmed"): ConceptKind {
  return { kind_id: id, tenant: "t", name: `Kind ${id}`, aliases: [], parent_kind_id: parent, origin: "induced", state, created_at: "x", updated_at: "x" };
}

const tree = kindTree([kind("a"), kind("b", "a"), kind("c", "b"), kind("d", null, "candidate")]);

describe("KindTree", () => {
  it("is a nav labelled Kinds with Unkinded last", () => {
    render(<KindTree tree={tree} />);
    const nav = screen.getByRole("navigation", { name: "Kinds" });
    const links = nav.querySelectorAll("a");
    expect(links[links.length - 1]).toHaveTextContent("Unkinded");
  });

  it("marks the selected kind with aria-current and opens its ancestors", () => {
    render(<KindTree tree={tree} selectedKindId="c" />);
    expect(screen.getByRole("link", { name: "Kind c" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "Collapse Kind a" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Collapse Kind b" })).toHaveAttribute("aria-expanded", "true");
  });

  it("starts collapsed with nothing selected, and toggles with aria-expanded", () => {
    render(<KindTree tree={tree} />);
    const button = screen.getByRole("button", { name: "Expand Kind a" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "Kind b" })).toBeNull();
    fireEvent.click(button);
    expect(screen.getByRole("button", { name: "Collapse Kind a" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: "Kind b" })).toBeInTheDocument();
  });

  it("says Candidate in text and links to ?kind=", () => {
    render(<KindTree tree={tree} />);
    expect(screen.getByRole("link", { name: /Kind d/ })).toHaveTextContent("Candidate");
    expect(screen.getByRole("link", { name: "Kind a" })).toHaveAttribute("href", "/ontology?kind=a");
  });

  it("marks Unkinded current when selected", () => {
    render(<KindTree tree={tree} unkindedSelected />);
    expect(screen.getByRole("link", { name: "Unkinded" })).toHaveAttribute("aria-current", "page");
  });

  it("says so when there are no kinds to show", () => {
    render(<KindTree tree={[]} />);
    expect(screen.getByText("No kinds to show")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Unkinded" })).toBeInTheDocument();
  });
});
