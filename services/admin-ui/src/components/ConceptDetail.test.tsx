import { render, screen, fireEvent, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConceptDetail } from "./ConceptDetail";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
}));

const base = {
  concept_id: "c1",
  tenant: "default",
  name: "lvl()",
  dedupe_key: "lvl",
  state: "confirmed" as const,
  aliases: ["level"],
  symbol_kind: "function",
  source_entity_id: "ent-src",
  extractor_version: "graphifyy/0.8.38",
  created_at: "2026-06-15T00:00:00Z",
  updated_at: "2026-06-15T00:00:00Z",
  neighbours_confirmed: [],
  neighbours_candidate: [],
};

const neighbour = {
  edge: {
    edge_id: "e1",
    tenant: "default",
    type: "calls",
    from_concept_id: "c1",
    to_concept_id: "c-read",
    state: "confirmed" as const,
    confidence: 0.98,
    created_at: "2026-06-15T00:00:00Z",
    updated_at: "2026-06-15T00:00:00Z",
  },
  peer: {
    concept_id: "c-read",
    tenant: "default",
    name: "read()",
    state: "confirmed" as const,
    aliases: [],
    updated_at: "2026-06-15T00:00:00Z",
  },
  evidence_entity_ids: ["ent-1"],
};

describe("ConceptDetail", () => {
  it("renders header, metadata, and empty neighbour state", () => {
    render(<ConceptDetail concept={base} />);
    expect(screen.getByText("lvl()")).toBeInTheDocument();
    expect(screen.getByText(/function/)).toBeInTheDocument();
    expect(screen.getByText("level")).toBeInTheDocument();
    expect(screen.getByText("source entity")).toHaveAttribute("href", "/entities/ent-src");
    expect(screen.getByText("graphifyy/0.8.38")).toBeInTheDocument();
    expect(screen.getByText("No confirmed neighbours.")).toBeInTheDocument();
  });

  it("renders neighbours by name (not UUID) and navigates on click", () => {
    const onNavigate = vi.fn();
    render(
      <ConceptDetail concept={{ ...base, neighbours_confirmed: [neighbour] }} onNavigate={onNavigate} />,
    );
    const peer = screen.getByText("read()");
    expect(peer).toBeInTheDocument();
    expect(screen.queryByText(/c-read/)).not.toBeInTheDocument();
    fireEvent.click(peer);
    expect(onNavigate).toHaveBeenCalledWith("c-read");
  });

  it("keeps review buttons out of the panel until the actions menu opens", () => {
    render(<ConceptDetail concept={{ ...base, neighbours_confirmed: [neighbour] }} />);
    expect(screen.getByRole("button", { name: /concept actions/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^promote$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^delete$/i })).not.toBeInTheDocument();
  });

  it("the tombstone confirmation opened from the actions menu stays open", () => {
    render(<ConceptDetail concept={base} />);
    fireEvent.keyDown(screen.getByRole("button", { name: /concept actions/i }), { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: /^tombstone$/i }));
    const dialog = screen.getByRole("alertdialog", { name: "Tombstone this concept?" });
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("shows per-group counts on the segmented switch", () => {
    render(<ConceptDetail concept={{ ...base, neighbours_confirmed: [neighbour] }} />);
    expect(screen.getByText(/Confirmed 1/)).toBeInTheDocument();
    expect(screen.getByText(/Candidate 0/)).toBeInTheDocument();
  });

  describe("Community section", () => {
    const community = { id: "k1", label: "Section parsing", size: 12 };

    it("shows the label and size, the summary when returned, and Show community", () => {
      const onShow = vi.fn();
      render(
        <ConceptDetail
          concept={{ ...base, community }}
          communitySummary="Parses sections."
          onShowCommunity={onShow}
        />,
      );
      const section = screen.getByRole("region", { name: "Community" });
      expect(within(section).getByText("Section parsing")).toBeInTheDocument();
      expect(within(section).getByText(/12 in view/)).toBeInTheDocument();
      expect(within(section).getByText("Parses sections.")).toBeInTheDocument();
      fireEvent.click(within(section).getByRole("button", { name: "Show community" }));
      expect(onShow).toHaveBeenCalledOnce();
    });

    it("shows no summary text and no hint of one when summary is null", () => {
      render(<ConceptDetail concept={{ ...base, community }} communitySummary={null} onShowCommunity={vi.fn()} />);
      const section = screen.getByRole("region", { name: "Community" });
      expect(section.querySelectorAll("p")).toHaveLength(1);
      expect(section).not.toHaveTextContent(/summary/i);
    });

    it("says so when the concept is not in a community", () => {
      render(<ConceptDetail concept={{ ...base, community: null }} onShowCommunity={vi.fn()} />);
      const section = screen.getByRole("region", { name: "Community" });
      expect(section).toHaveTextContent("Not in a community yet.");
      expect(within(section).queryByRole("button")).toBeNull();
    });

    it("leaves the section out when the payload has no community field", () => {
      render(<ConceptDetail concept={base} />);
      expect(screen.queryByRole("region", { name: "Community" })).toBeNull();
    });
  });
});
