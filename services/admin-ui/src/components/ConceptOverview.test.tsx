import { render, screen } from "@testing-library/react";
import type { ConceptKind } from "@opencg/shared";
import { describe, expect, it } from "vitest";

import { ConceptOverview } from "./ConceptOverview";

const kind = (id: string, name: string): ConceptKind => ({
  kind_id: id, tenant: "t", name, aliases: [], origin: "induced", state: "confirmed", created_at: "x", updated_at: "x",
});

describe("ConceptOverview", () => {
  it("shows the definition, aliases and the kind with its trail", () => {
    render(<ConceptOverview description="A transfer service." aliases={["e-Transfer"]} trail={[kind("p", "Product"), kind("r", "Payment rail")]} />);
    expect(screen.getByRole("heading", { level: 2, name: "Definition" })).toBeInTheDocument();
    expect(screen.getByText("A transfer service.")).toBeInTheDocument();
    expect(screen.getByText("e-Transfer")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Payment rail" })[0]).toHaveAttribute("href", "/ontology/kinds/r");
  });

  it("says No kind for an unkinded concept", () => {
    render(<ConceptOverview description="x" aliases={[]} trail={[]} />);
    expect(screen.getByText("No kind")).toBeInTheDocument();
  });

  it("copes with a partial view that has no definition", () => {
    render(<ConceptOverview aliases={[]} trail={[]} />);
    expect(screen.getByText("No definition to show")).toBeInTheDocument();
    expect(screen.getByText("No aliases to show")).toBeInTheDocument();
  });
});
