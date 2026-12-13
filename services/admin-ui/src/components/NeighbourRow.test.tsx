import { render, screen, fireEvent } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Neighbour } from "@opencg/shared";
import { NeighbourRow } from "./NeighbourRow";

const neighbour: Neighbour = {
  edge: {
    edge_id: "e1",
    tenant: "default",
    type: "calls",
    from_concept_id: "c-aaaaaaaa",
    to_concept_id: "c-bbbbbbbb",
    state: "confirmed" as const,
    confidence: 0.98,
    created_at: "2026-06-15T00:00:00Z",
    updated_at: "2026-06-15T00:00:00Z",
  },
  peer: {
    concept_id: "c-bbbbbbbb",
    tenant: "default",
    name: "read()",
    state: "confirmed" as const,
    aliases: [],
    updated_at: "2026-06-15T00:00:00Z",
  },
  evidence_entity_ids: ["ent-1"],
};

const props = { conceptId: "c-aaaaaaaa", conceptName: "parse()" };

function renderRow(row: Neighbour = neighbour, onNavigate = () => {}) {
  return render(
    <ul>
      <NeighbourRow neighbour={row} onNavigate={onNavigate} {...props} />
    </ul>,
  );
}

describe("NeighbourRow", () => {
  it("reads as a sentence naming both concepts, never a raw UUID", () => {
    renderRow();
    expect(screen.getByText(/parse\(\)/).closest("p")).toHaveTextContent("parse() calls read()");
    expect(screen.queryByText(/c-bbbbbbbb/)).not.toBeInTheDocument();
    expect(screen.getByText("0.98")).toBeInTheDocument();
  });

  it("puts the peer first for an incoming relationship", () => {
    const incoming = { ...neighbour, edge: { ...neighbour.edge, from_concept_id: "c-bbbbbbbb", to_concept_id: "c-aaaaaaaa" } };
    renderRow(incoming);
    expect(screen.getByRole("button", { name: "read()" }).closest("p")).toHaveTextContent("read() calls parse()");
  });

  it("navigates to the peer concept on click", () => {
    const onNavigate = vi.fn();
    renderRow(neighbour, onNavigate);
    fireEvent.click(screen.getByRole("button", { name: "read()" }));
    expect(onNavigate).toHaveBeenCalledWith("c-bbbbbbbb");
  });

  it("names its evidence and has no per-row review buttons", () => {
    renderRow({
      ...neighbour,
      evidence: [{ entity_id: "ent-1", document_id: "doc-1", document_title: "Reader guide", span: "parse calls read" }],
    });
    expect(screen.getByRole("link", { name: "Reader guide" })).toHaveAttribute("href", "/entities/doc-1");
    expect(screen.queryByRole("button", { name: /promote|demote|edit|delete/i })).not.toBeInTheDocument();
  });

  it("links bare evidence IDs from an older pipeline", () => {
    renderRow();
    expect(screen.getByRole("link", { name: "Untitled source" })).toHaveAttribute("href", "/entities/ent-1");
  });
});
