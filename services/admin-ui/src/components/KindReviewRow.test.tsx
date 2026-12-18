import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { KindReviewRow } from "./KindReviewRow";
import { fixtureKind } from "./ontology-kind-fixtures";

const candidate = fixtureKind("rail", "Payment rail", null, "candidate", { definition: "Moves money." });
const examples = ["a", "b", "c", "d"].map((id) => ({ concept_id: id, name: `Concept ${id}` }));

describe("KindReviewRow", () => {
  it("omits the candidate aliases section when the field is absent or null", () => {
    const { rerender } = render(<KindReviewRow kind={candidate} />);
    expect(screen.queryByText("Candidate aliases")).toBeNull();
    rerender(<KindReviewRow kind={{ ...candidate, candidate_aliases: null }} />);
    expect(screen.queryByText("Candidate aliases")).toBeNull();
  });

  it("says so when the array is empty", () => {
    render(<KindReviewRow kind={{ ...candidate, candidate_aliases: [] }} />);
    expect(screen.getByText("No candidate aliases to show")).toBeInTheDocument();
  });

  it("shows up to three example concepts linked to their pages, or says none to show", () => {
    const { rerender } = render(<KindReviewRow kind={candidate} examples={examples} />);
    expect(screen.getAllByRole("link", { name: /^Concept / })).toHaveLength(3);
    expect(screen.getByRole("link", { name: "Concept a" })).toHaveAttribute("href", "/ontology/concepts/a");
    rerender(<KindReviewRow kind={candidate} />);
    expect(screen.getByText("No concepts to show")).toBeInTheDocument();
  });

  it("links the kind name and states origin and Candidate as text", () => {
    render(<KindReviewRow kind={candidate} />);
    expect(screen.getByRole("link", { name: /Payment rail/ })).toHaveAttribute("href", "/ontology/kinds/rail");
    expect(screen.getByText("Candidate")).toBeInTheDocument();
    expect(screen.getByText("Induced")).toBeInTheDocument();
  });

  it("fires confirm, reject and alias callbacks with ids", () => {
    const cb = { onConfirm: vi.fn(), onReject: vi.fn(), onPromoteAlias: vi.fn(), onRejectAlias: vi.fn() };
    render(<KindReviewRow kind={{ ...candidate, candidate_aliases: [{ label_id: "l1", value: "Rail" }] }} {...cb} />);
    fireEvent.click(screen.getByRole("button", { name: "Confirm kind Payment rail" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject kind Payment rail" }));
    fireEvent.click(screen.getByRole("button", { name: "Promote alias Rail" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject alias Rail" }));
    expect(cb.onConfirm).toHaveBeenCalledWith("rail");
    expect(cb.onReject).toHaveBeenCalledWith("rail");
    expect(cb.onPromoteAlias).toHaveBeenCalledWith("l1");
    expect(cb.onRejectAlias).toHaveBeenCalledWith("l1");
  });

  it("offers Confirm and Reject only for candidates", () => {
    render(<KindReviewRow kind={{ ...candidate, state: "confirmed" }} onConfirm={() => {}} onReject={() => {}} />);
    expect(screen.queryByRole("button", { name: /Confirm kind/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Reject kind/ })).toBeNull();
  });

  it("opens the row menu and fires Merge into…", async () => {
    const onMerge = vi.fn();
    render(<KindReviewRow kind={candidate} onMerge={onMerge} onRename={() => {}} />);
    const trigger = screen.getByRole("button", { name: "More actions for Payment rail" });
    fireEvent.keyDown(trigger, { key: "Enter" });
    fireEvent.click(await screen.findByRole("menuitem", { name: "Merge into…" }));
    expect(onMerge).toHaveBeenCalledWith("rail");
  });
});
