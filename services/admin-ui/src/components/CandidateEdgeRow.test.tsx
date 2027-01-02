import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CandidateEdgeRow } from "./CandidateEdgeRow";
import { AML_MANUAL, KYC_PROCEDURES, VOCABULARY, candidate, evidence } from "./fixtures-candidates";

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

function renderRow(props: Partial<React.ComponentProps<typeof CandidateEdgeRow>> = {}) {
  return render(
    <ul>
      <CandidateEdgeRow edge={candidate("e1")} typeDescription={VOCABULARY[0].description} {...props} />
    </ul>,
  );
}

describe("CandidateEdgeRow", () => {
  it("reads as a sentence with the type's description and both concepts' descriptions", () => {
    renderRow();
    expect(screen.getByRole("article", { name: "Transaction Monitoring Threshold Tuning depends on AML/ATF Policy" })).toBeInTheDocument();
    expect(screen.getByText(VOCABULARY[0].description)).toBeInTheDocument();
    expect(screen.getByText(/flooding analysts/)).toBeInTheDocument();
    expect(screen.getByText(/anti-terrorist-financing policy/)).toBeInTheDocument();
    expect(screen.getByText("depends_on")).toBeInTheDocument();
  });

  it("shows no UUID", () => {
    const id = "0b9d2c84-5c1e-4f0e-9a51-0f6f0c7a9e11";
    const { container } = renderRow({
      edge: candidate(id, { from_concept_id: id, to_concept_id: id, evidence: [evidence(1, [id, "AML Programme Manual"], { entity_id: id })] }),
    });
    expect(container.textContent).not.toMatch(UUID);
  });

  it("leaves out a missing description rather than saying so", () => {
    renderRow({ edge: candidate("e1", { from_concept_description: null, to_concept_description: null }) });
    expect(screen.queryByText(/No description/)).not.toBeInTheDocument();
    expect(screen.queryByRole("term")).not.toBeInTheDocument();
  });

  it("shows the evidence passage with its source and heading", () => {
    renderRow();
    expect(screen.getByRole("link", { name: "AML Programme Manual" })).toHaveAttribute("href", "/entities/d-aml");
    expect(screen.getByText(/Monitoring › Thresholds/)).toBeInTheDocument();
    expect(screen.getByText(/Chief Anti-Money Laundering Officer/)).toBeInTheDocument();
  });

  it("shows the source and heading alone without a passage", () => {
    renderRow({ edge: candidate("e1", { evidence: [evidence(1, AML_MANUAL)] }) });
    expect(screen.getByRole("link", { name: "AML Programme Manual" })).toBeInTheDocument();
    expect(document.querySelector("blockquote")).toBeNull();
  });

  it("lists further sources after the strongest", () => {
    renderRow({ edge: candidate("e1", { evidence: [evidence(1, AML_MANUAL, { span: "x" }), evidence(2, KYC_PROCEDURES)] }) });
    expect(screen.getByText("Also in")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "KYC procedures" })).toBeInTheDocument();
  });

  it("shows confidence as a labelled bar, or not at all", () => {
    const { rerender } = renderRow();
    expect(screen.getByTitle("Confidence")).toHaveTextContent("Confidence0.72");
    rerender(
      <ul>
        <CandidateEdgeRow edge={candidate("e1")} showConfidence={false} />
      </ul>,
    );
    expect(screen.queryByTitle("Confidence")).not.toBeInTheDocument();
  });

  it("offers Promote and Reject, and no Demote or Delete", () => {
    const onPromote = vi.fn();
    const onReject = vi.fn();
    renderRow({ onPromote, onReject });
    fireEvent.click(screen.getByRole("button", { name: "Promote" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(onPromote).toHaveBeenCalledOnce();
    expect(onReject).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: /Demote|Delete/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^More actions/ })).toBeInTheDocument();
  });

  it("opens either concept from its name", () => {
    const onOpenConcept = vi.fn();
    renderRow({ onOpenConcept });
    const to = screen.getByRole("button", { name: "AML/ATF Policy" });
    fireEvent.click(to);
    expect(onOpenConcept).toHaveBeenCalledWith("e1-to", to);
  });

  it("passes Shift with a checkbox click for range selection", () => {
    const onToggle = vi.fn();
    renderRow({ onToggle });
    const box = screen.getByRole("checkbox", { name: /^Select: Transaction Monitoring/ });
    fireEvent.click(box);
    fireEvent.click(box, { shiftKey: true });
    expect(onToggle.mock.calls).toEqual([[false], [true]]);
  });

  it("is in the tab order only as the current row", () => {
    const { rerender } = renderRow({ current: false });
    expect(screen.getByRole("article")).toHaveAttribute("tabindex", "-1");
    rerender(
      <ul>
        <CandidateEdgeRow edge={candidate("e1")} current />
      </ul>,
    );
    expect(screen.getByRole("article")).toHaveAttribute("tabindex", "0");
  });

  it("names a failed write on the row", () => {
    renderRow({ error: "Couldn't promote this relationship (HTTP 409)." });
    expect(screen.getByRole("article")).toHaveAccessibleDescription("Couldn't promote this relationship (HTTP 409).");
  });

  it("offers a reader no review actions", () => {
    renderRow();
    expect(screen.queryByRole("button", { name: "Promote" })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });
});
