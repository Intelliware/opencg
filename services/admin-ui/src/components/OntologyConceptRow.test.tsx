import { render, screen } from "@testing-library/react";
import type { ConceptListItem } from "@opencg/shared";
import { describe, expect, it } from "vitest";

import { OntologyConceptRow } from "./OntologyConceptRow";

const concept: ConceptListItem = {
  concept_id: "c1", tenant: "t", name: "Interac e-Transfer", state: "confirmed", aliases: ["a", "b", "c", "d"], updated_at: "x",
};

describe("OntologyConceptRow", () => {
  it("links to the concept page and shows up to three aliases", () => {
    render(<OntologyConceptRow concept={concept} />);
    expect(screen.getByRole("link")).toHaveAttribute("href", "/ontology/concepts/c1");
    expect(screen.getByText("a, b, c")).toBeInTheDocument();
  });

  it("says the state in text", () => {
    render(<OntologyConceptRow concept={{ ...concept, state: "candidate" }} />);
    expect(screen.getByText("Candidate")).toBeInTheDocument();
  });

  it("shows the kind name in search results", () => {
    render(<OntologyConceptRow concept={concept} kind={{ kind_id: "k", name: "Payment rail" }} />);
    expect(screen.getByText("Payment rail")).toBeInTheDocument();
  });
});
