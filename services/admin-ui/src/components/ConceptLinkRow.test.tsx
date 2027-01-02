import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ConceptLink } from "@opencg/shared";
import { describe, expect, it, vi } from "vitest";

import { ConceptLinkRow } from "./ConceptLinkRow";

const link = (over: Partial<ConceptLink> = {}): ConceptLink => ({
  link_id: "l1", tenant: "t", concept_id: "c", link_type: "documented_in", entity_id: "e1", origin: "manual",
  state: "candidate", evidence_entity_ids: [], created_at: "x", updated_at: "x", ...over,
});

describe("ConceptLinkRow", () => {
  it("shows the state as text and links entity targets", () => {
    render(<ConceptLinkRow link={link()} target={{ title: "Doc", source_uri: "git://x" }} />);
    expect(screen.getByText("Candidate")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Doc" })).toHaveAttribute("href", "/entities/e1");
  });

  it("shows an IRI target with its label and no entity link", () => {
    render(<ConceptLinkRow link={link({ entity_id: null, target_iri: "https://a.example/x", label: "Guide", state: "confirmed" })} />);
    expect(screen.getByText("Confirmed")).toBeInTheDocument();
    expect(screen.getByText("Guide")).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("renders only supplied actions and fires them", () => {
    const onPromote = vi.fn();
    const onReject = vi.fn();
    const onEdit = vi.fn();
    render(<ConceptLinkRow link={link()} onPromote={onPromote} onReject={onReject} onEdit={onEdit} />);
    fireEvent.click(screen.getByRole("button", { name: "Promote link documented_in" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject link documented_in" }));
    fireEvent.click(screen.getByRole("button", { name: "Edit link documented_in" }));
    expect([onPromote, onReject, onEdit].every((f) => f.mock.calls.length === 1)).toBe(true);
    expect(screen.queryByRole("button", { name: /Demote|Remove/ })).toBeNull();
  });

  it("offers Demote only on confirmed links", () => {
    const onDemote = vi.fn();
    render(<ConceptLinkRow link={link({ state: "confirmed" })} onDemote={onDemote} onPromote={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Demote link documented_in" }));
    expect(onDemote).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: /Promote/ })).toBeNull();
  });

  it("loads lineage once however often the disclosure opens", async () => {
    const loadLineage = vi.fn().mockResolvedValue([]);
    render(<ConceptLinkRow link={link()} loadLineage={loadLineage} />);
    const button = screen.getByRole("button", { name: "Where this came from" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    await waitFor(() => expect(screen.getByText("No lineage to show")).toBeInTheDocument());
    fireEvent.click(button);
    fireEvent.click(button);
    expect(loadLineage).toHaveBeenCalledTimes(1);
  });
});
