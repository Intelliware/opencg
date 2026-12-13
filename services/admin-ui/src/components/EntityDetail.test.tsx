import { render, screen, fireEvent } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EntityDetail } from "./EntityDetail";

const base = {
  entity_id: "e1",
  tenant: "default",
  source: "git",
  source_uri: "git://x/y",
  title: "y",
  classification: "internal",
  freshness_state: "fresh",
  updated_at: new Date("2026-06-11T12:00:00Z").toISOString(),
  tombstoned_at: null,
  body: "hello world",
  content_hash: "deadbeef" + "1234".repeat(8),
  metadata: { path: "y" },
  source_revision: "abc",
  parent_entity_id: null,
  created_at: new Date("2026-06-11T12:00:00Z").toISOString(),
  ingested_at: new Date("2026-06-11T12:00:00Z").toISOString(),
  last_verified_at: new Date("2026-06-11T12:00:00Z").toISOString(),
  lineage: { parent: null, children: [] },
  audit_appearances: [],
};

describe("EntityDetail", () => {
  it("renders the core entity fields", () => {
    render(<EntityDetail entity={base} />);
    expect(screen.getByText("y")).toBeInTheDocument();
    expect(screen.getByText("e1")).toBeInTheDocument();
    expect(screen.getByText("internal")).toBeInTheDocument();
    expect(screen.getByText("hello world")).toBeInTheDocument();
  });

  it("shows the tombstoned banner when tombstoned_at is set", () => {
    render(<EntityDetail entity={{ ...base, tombstoned_at: new Date().toISOString() }} />);
    expect(screen.getByText(/Tombstoned at/)).toBeInTheDocument();
  });

  it("hides the tombstone action when no callback is provided", () => {
    render(<EntityDetail entity={base} />);
    expect(screen.queryByText("Tombstone")).toBeNull();
  });

  it("fires the tombstone callback", () => {
    const fn = vi.fn();
    render(<EntityDetail entity={base} onTombstone={fn} />);
    fireEvent.click(screen.getByText("Tombstone"));
    expect(fn).toHaveBeenCalled();
  });

  it("renders children links when lineage has children", () => {
    render(
      <EntityDetail
        entity={{
          ...base,
          lineage: {
            parent: null,
            children: [{ entity_id: "c1", title: "chunk 0", source_uri: "git://x#0" }],
          },
        }}
      />,
    );
    const link = screen.getByText("chunk 0");
    expect(link).toBeInTheDocument();
    expect(link.closest("a")).toHaveAttribute("href", "/entities/c1");
  });

  it("gives each stacked child link a 24 px target", () => {
    render(
      <EntityDetail
        entity={{
          ...base,
          lineage: {
            parent: null,
            children: [
              { entity_id: "c1", title: "chunk 0", source_uri: "git://x#0" },
              { entity_id: "c2", title: "chunk 1", source_uri: "git://x#1" },
            ],
          },
        }}
      />,
    );
    // text-xs is a 16 px line; py-1 on a block-level box makes it 24 px.
    for (const name of ["chunk 0", "chunk 1"]) {
      expect(screen.getByRole("link", { name })).toHaveClass("inline-block", "py-1");
    }
  });

  it("offers a show-full-body toggle for long bodies", () => {
    const longBody = "x".repeat(60_000);
    const onToggle = vi.fn();
    render(
      <EntityDetail
        entity={{ ...base, body: longBody }}
        showFullBody={false}
        onToggleFullBody={onToggle}
      />,
    );
    const button = screen.getByText(/Show full body/);
    fireEvent.click(button);
    expect(onToggle).toHaveBeenCalled();
  });

  it("renders recent audit appearances", () => {
    render(
      <EntityDetail
        entity={{
          ...base,
          audit_appearances: [
            {
              id: 9,
              created_at: new Date("2026-06-11T12:10:00Z").toISOString(),
              correlation_id: "corr-9",
              tool: "retrieve_for_context",
              query: "prompt caching",
              outcome: "ok",
            },
          ],
        }}
      />,
    );
    const link = screen.getByText("prompt caching");
    expect(link).toHaveAttribute("href", "/queries/9");
    // It sits in a line of text, so it can't rely on colour alone (axe link-in-text-block).
    expect(link).toHaveClass("underline");
  });
});

describe("EntityDetail inside the detail page", () => {
  it("leaves the title and tombstone badge to the page header", () => {
    render(<EntityDetail entity={{ ...base, title: "unique-title", tombstoned_at: new Date().toISOString() }} showTitle={false} />);
    expect(screen.queryByText("unique-title")).toBeNull();
    expect(screen.queryByText(/Tombstoned at/)).toBeNull();
  });

  it("titles its sections with h2s, under the page's h1", () => {
    render(<EntityDetail entity={base} showTitle={false} />);
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Lineage",
      "Body",
      "Metadata",
      "Recent audit appearances (0)",
    ]);
    expect(screen.queryByRole("heading", { level: 3 })).toBeNull();
  });

  it("shows Description, Document type and Owner above the metadata", () => {
    render(
      <EntityDetail
        entity={{
          ...base,
          description: "What this policy is for.",
          doc_type: "policy",
          owner: "Chief Human Resources Officer",
          lineage: {
            parent: null,
            children: [
              { entity_id: "c1", title: "y (chunk 0)", source_uri: "u#0", description: "Chunk lead." },
              { entity_id: "c2", title: "y (chunk 1)", source_uri: "u#1", description: null },
            ],
          },
        }}
      />,
    );
    const description = screen.getByText("What this policy is for.");
    const metadata = screen.getByRole("heading", { name: "Metadata" });
    expect(
      description.compareDocumentPosition(metadata) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(screen.getByText("Document type")).toBeInTheDocument();
    expect(screen.getByText("policy")).toBeInTheDocument();
    expect(screen.getByText("Owner")).toBeInTheDocument();
    expect(screen.getByText("Chunk lead.")).toBeInTheDocument();
  });

  it("without a description shows no Document type or Owner rows", () => {
    render(<EntityDetail entity={{ ...base, description: null }} />);
    expect(screen.getByText("No description.")).toBeInTheDocument();
    expect(screen.queryByText("Document type")).not.toBeInTheDocument();
    expect(screen.queryByText("Owner")).not.toBeInTheDocument();
  });

  it("offers Edit only to admins, and not on a tombstoned entity", () => {
    const onSave = vi.fn();
    const { rerender } = render(<EntityDetail entity={{ ...base, description: "d" }} />);
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    rerender(
      <EntityDetail entity={{ ...base, description: "d" }} canEditDescription onSaveDescription={onSave} />,
    );
    expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
    rerender(
      <EntityDetail
        entity={{ ...base, description: "d", tombstoned_at: new Date().toISOString() }}
        canEditDescription
        onSaveDescription={onSave}
      />,
    );
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  });

  it("shows the Understanding section on a document, with the score and rating control", () => {
    render(
      <EntityDetail
        entity={{
          ...base,
          understanding: "A short policy that says how staff report wrongdoing and to whom.",
          understanding_meta: { model: "gemma4:31b", generated_at: "2026-12-11T09:00:00Z" },
          quality_score: 4.2,
          quality_rating_count: 5,
        }}
        onRateUnderstanding={vi.fn()}
      />,
    );
    expect(screen.getByText("Understanding")).toBeInTheDocument();
    expect(screen.getByTestId("quality-score")).toHaveTextContent("4.2 · 5 ratings");
    expect(screen.getAllByRole("radio")).toHaveLength(5);
  });

  it("says a document has no understanding yet", () => {
    render(<EntityDetail entity={base} />);
    expect(screen.getByText("No understanding yet.")).toBeInTheDocument();
  });

  it("shows no Understanding section on a chunk", () => {
    render(<EntityDetail entity={{ ...base, parent_entity_id: "p0" }} />);
    expect(screen.queryByText("Understanding")).not.toBeInTheDocument();
    expect(screen.queryByTestId("understanding-card")).not.toBeInTheDocument();
  });

  it("makes the rating read-only on a tombstoned document", () => {
    render(
      <EntityDetail
        entity={{
          ...base,
          tombstoned_at: new Date("2026-06-12T00:00:00Z").toISOString(),
          understanding: "A short policy that says how staff report wrongdoing and to whom.",
        }}
        onRateUnderstanding={vi.fn()}
      />,
    );
    for (const radio of screen.getAllByRole("radio")) expect(radio).toBeDisabled();
  });
});
