import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ConceptRelations } from "./ConceptRelations";

const peer = (id: string) => ({ concept_id: id, tenant: "t", name: `Concept ${id}`, state: "confirmed" as const, aliases: [], updated_at: "x" });

describe("ConceptRelations", () => {
  it("groups neighbours by relationship type", () => {
    render(
      <ConceptRelations
        groups={[
          { type: "depends_on", items: [{ edgeId: "e1", state: "confirmed", peer: peer("a") }] },
          { type: "related_to", items: [{ edgeId: "e2", state: "candidate", peer: peer("b") }] },
        ]}
      />,
    );
    expect(screen.getByRole("heading", { level: 2, name: "Related" })).toBeInTheDocument();
    expect(screen.getByText("depends_on")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Concept b" })).toHaveAttribute("href", "/ontology/concepts/b");
    expect(screen.getByText("Candidate")).toBeInTheDocument();
  });

  it("puts the page's row menu beside each neighbour", () => {
    render(
      <ConceptRelations
        groups={[{ type: "depends_on", items: [{ edgeId: "e1", state: "confirmed", peer: peer("a") }] }]}
        renderMenu={(item) => <button type="button">Menu for {item.edgeId}</button>}
      />,
    );
    expect(screen.getByRole("button", { name: "Menu for e1" })).toBeInTheDocument();
  });

  it("says nothing to show when empty", () => {
    render(<ConceptRelations groups={[]} />);
    expect(screen.getByText("No related concepts to show")).toBeInTheDocument();
  });
});
