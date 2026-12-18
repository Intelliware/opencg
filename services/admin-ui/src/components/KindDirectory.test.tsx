import { render, screen } from "@testing-library/react";
import type { ConceptKind } from "@opencg/shared";
import { describe, expect, it } from "vitest";

import { KindDirectory } from "./KindDirectory";

const kind = (id: string, over: Partial<ConceptKind> = {}): ConceptKind => ({
  kind_id: id, tenant: "t", name: `Kind ${id}`, aliases: [], origin: "induced", state: "confirmed", created_at: "x", updated_at: "x", ...over,
});

describe("KindDirectory", () => {
  it("links each kind to its concepts and shows its definition", () => {
    render(<KindDirectory kinds={[kind("a", { definition: "Things that move money" }), kind("b", { state: "candidate" })]} />);
    expect(screen.getByRole("link", { name: /Kind a/ })).toHaveAttribute("href", "/ontology?kind=a");
    expect(screen.getByText("Things that move money")).toBeInTheDocument();
    expect(screen.getByText("Candidate")).toBeInTheDocument();
  });

  it("says there are no kinds to show, without counts", () => {
    render(<KindDirectory kinds={[]} />);
    expect(screen.getByText("No kinds to show")).toBeInTheDocument();
  });
});
