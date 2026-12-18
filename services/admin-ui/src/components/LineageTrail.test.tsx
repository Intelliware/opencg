import { fireEvent, render, screen } from "@testing-library/react";
import type { LineageRow } from "@opencg/shared";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BACKFILL_NOTE, LineageTrail } from "./LineageTrail";

function row(id: number, activity: LineageRow["activity"], extra: Partial<LineageRow> = {}): LineageRow {
  return {
    provenance_id: id, target_kind: "concept", target_id: "c1", activity, activity_id: `a${id}`, agent: "alice",
    detail: {}, at: "2026-12-04T10:00:00Z", backfilled: false, inputs: [], ...extra,
  };
}
const doc = { role: "derived_from" as const, entity_id: "chunk", parent_entity_id: "d1", title: "runbook.md", source_uri: "payments/runbook.md", source_revision: "a1b2c3d4e5", classification: "internal" };

afterEach(() => vi.unstubAllGlobals());

describe("LineageTrail", () => {
  it("says there is no lineage to show", () => {
    render(<LineageTrail rows={[]} />);
    expect(screen.getByText("No lineage to show")).toBeInTheDocument();
  });

  it("renders an extraction with its document, revision and a link to the entity", () => {
    render(<LineageTrail rows={[row(1, "extraction", { inputs: [doc], detail: { model: "gemma4", prompt_version: "v3" } })]} />);
    expect(screen.getByText("Extracted from")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "runbook.md" })).toHaveAttribute("href", "/entities/d1");
    expect(screen.getByText(/@ a1b2c3d/)).toBeInTheDocument();
    expect(screen.getByText("model gemma4 · prompt v3")).toBeInTheDocument();
    expect(document.querySelector("time")).toHaveAttribute("datetime", "2026-12-04T10:00:00Z");
  });

  it("folds extractions from one document into a mention count", () => {
    render(<LineageTrail rows={[row(1, "extraction", { inputs: [doc] }), row(2, "extraction", { inputs: [doc] }), row(3, "extraction", { inputs: [doc] })]} />);
    expect(screen.getByText(/· 3 mentions/)).toBeInTheDocument();
  });

  it("folds an induction's documents after the first three", () => {
    const inputs = ["a", "b", "c", "d", "e"].map((n) => ({ role: "used" as const, entity_id: n, title: `Doc ${n}` }));
    render(<LineageTrail rows={[row(1, "kind_induction", { inputs })]} />);
    expect(screen.getByText("Kinds induced from a sample")).toBeInTheDocument();
    expect(screen.getByText("2 more documents")).toBeInTheDocument();
  });

  it("nests a merged element's rows under the merge", () => {
    const merge = row(9, "merge", { inputs: [{ role: "derived_from", element_kind: "concept", element_id: "old" }], detail: { absorbed_name: "e-Transfer" } });
    const old = row(4, "extraction", { target_id: "old", via: { element_kind: "concept", element_id: "old" }, inputs: [doc] });
    render(<LineageTrail rows={[merge, old]} />);
    expect(screen.getByText("Before the merge: e-Transfer")).toBeInTheDocument();
  });

  it("falls back to a generic name for an absorbed element", () => {
    const merge = row(9, "merge", { inputs: [{ role: "derived_from", element_kind: "concept", element_id: "old" }] });
    const old = row(4, "edit", { target_id: "old", via: { element_kind: "concept", element_id: "old" } });
    render(<LineageTrail rows={[merge, old]} />);
    expect(screen.getByText("Before the merge: Merged concept")).toBeInTheDocument();
  });

  it("notes a backfilled row", () => {
    render(<LineageTrail rows={[row(1, "backfill", { backfilled: true })]} />);
    expect(screen.getByText(BACKFILL_NOTE)).toBeInTheDocument();
  });

  it("shows 20 items, then all on Show all, with no request and no talk of hidden rows", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const rows = Array.from({ length: 25 }, (_, i) => row(i + 1, i % 2 ? "edit" : "classification"));
    const { container } = render(<LineageTrail rows={rows} />);
    expect(container.querySelectorAll("ol > li")).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Show all" }));
    expect(container.querySelectorAll("ol > li")).toHaveLength(25);
    expect(screen.queryByRole("button", { name: "Show all" })).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(container.textContent ?? "").not.toMatch(/hidden|withheld|restricted/i);
  });
});
