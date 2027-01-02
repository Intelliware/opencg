import { render, screen } from "@testing-library/react";
import type { ConceptListItem } from "@opencg/shared";
import { describe, expect, it } from "vitest";

import type { HierarchyItem } from "@/lib/ontology";

import { ConceptHierarchy } from "./ConceptHierarchy";

const peer = (id: string): ConceptListItem => ({ concept_id: id, tenant: "t", name: `Concept ${id}`, state: "confirmed", aliases: [], updated_at: "x" });
const item = (id: string, state: HierarchyItem["state"] = "confirmed"): HierarchyItem => ({ edgeId: `e${id}`, state, peer: peer(id) });

describe("ConceptHierarchy", () => {
  it("lists broader and narrower concepts as links", () => {
    render(<ConceptHierarchy broader={[item("up")]} narrower={[item("down", "candidate")]} />);
    expect(screen.getByRole("heading", { level: 2, name: "Broader and narrower" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Concept up" })).toHaveAttribute("href", "/ontology/concepts/up");
    expect(screen.getByText("Candidate")).toBeInTheDocument();
  });

  it("says nothing to show for an empty side", () => {
    render(<ConceptHierarchy broader={[]} narrower={[]} />);
    expect(screen.getByText("No broader concepts to show")).toBeInTheDocument();
    expect(screen.getByText("No narrower concepts to show")).toBeInTheDocument();
  });

  it("renders nothing when the vocabulary has no broader type", () => {
    const { container } = render(<ConceptHierarchy broader={[item("up")]} narrower={[]} hasBroaderType={false} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders a row menu when given one", () => {
    render(<ConceptHierarchy broader={[item("up")]} narrower={[]} renderMenu={(i) => <button>Menu for {i.peer.name}</button>} />);
    expect(screen.getByRole("button", { name: "Menu for Concept up" })).toBeInTheDocument();
  });
});
