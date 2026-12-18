import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { RelationshipEdge } from "@opencg/shared";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fixtureKinds } from "@/components/ontology-kind-fixtures";
import type { HierarchyItem } from "@/lib/ontology";

const nav = vi.hoisted(() => ({ refresh: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => nav }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), message: vi.fn() } }));
vi.mock("@/lib/concept-panel", () => ({ useConceptPanel: () => ({ open: () => {} }) }));

const { ConceptActions, RelationshipSections } = await import("./ConceptActions");
const { runPageAction } = await import("@/lib/page-actions");

const fetchMock = vi.fn<typeof fetch>();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const calls = () => fetchMock.mock.calls.map(([url, init]) => [init?.method, String(url).replace("/api/proxy/graph/", ""), init?.body ? JSON.parse(String(init.body)) : undefined]);

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => json({}));
  nav.refresh.mockReset();
  nav.push.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

const concept = { concept_id: "c1", name: "Interac e-Transfer", description: "Old text.", aliases: ["e-Transfer"], state: "confirmed" as const, kind_id: "rail" };
const T = "2026-12-01T00:00:00Z";
const menuOf = async (name: string) => {
  fireEvent.keyDown(screen.getByRole("button", { name }), { key: "Enter" });
};

describe("ConceptActions", () => {
  it("assigns a kind, and clears it with No kind", async () => {
    render(<ConceptActions concept={concept} kinds={fixtureKinds} />);
    fireEvent.click(screen.getByRole("button", { name: "Assign kind" }));
    fireEvent.click(await screen.findByRole("option", { name: "Card" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: "Assign kind" }));
    fireEvent.click(await screen.findByRole("option", { name: /^No kind/ }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalledTimes(2));
    expect(calls()).toEqual([
      ["PATCH", "concepts/c1", { kind_id: "card", reason: "admin edit" }],
      ["PATCH", "concepts/c1", { kind_id: null, reason: "admin edit" }],
    ]);
  });

  it("edits the definition and aliases, with the visibility notice", async () => {
    render(<ConceptActions concept={concept} kinds={fixtureKinds} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(await screen.findByRole("note")).toHaveTextContent("Text you write here is shown to everyone who can see this concept.");
    fireEvent.change(screen.getByLabelText("Definition"), { target: { value: " New text. " } });
    fireEvent.change(screen.getByLabelText("Aliases, separated by commas"), { target: { value: "e-Transfer, INTERAC , " } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
    expect(calls()).toEqual([["PATCH", "concepts/c1", { description: "New text.", aliases: ["e-Transfer", "INTERAC"], reason: "admin edit" }]]);
  });

  it("demotes a confirmed concept, promotes a candidate, and tombstones after a confirm", async () => {
    const view = render(<ConceptActions concept={concept} kinds={fixtureKinds} />);
    await menuOf("More actions for Interac e-Transfer");
    expect(screen.queryByRole("menuitem", { name: "Promote" })).toBeNull();
    fireEvent.click(await screen.findByRole("menuitem", { name: "Demote" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
    view.unmount();
    render(<ConceptActions concept={{ ...concept, state: "candidate" }} kinds={fixtureKinds} />);
    await menuOf("More actions for Interac e-Transfer");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Promote" }));
    await waitFor(() => expect(calls()).toHaveLength(2));
    await menuOf("More actions for Interac e-Transfer");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Tombstone…" }));
    expect(calls()).toHaveLength(2);
    fireEvent.click(await screen.findByRole("button", { name: "Tombstone concept" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ontology"));
    expect(calls()).toEqual([
      ["POST", "concepts/c1/demote", { reason: "admin review" }],
      ["POST", "concepts/c1/promote", { reason: "admin review" }],
      ["DELETE", "concepts/c1", { reason: "admin review" }],
    ]);
  });

  it("opens the assign and edit dialogs from the palette's page actions", async () => {
    render(<ConceptActions concept={concept} kinds={fixtureKinds} />);
    runPageAction("concept-assign-kind");
    expect(await screen.findByRole("option", { name: "Card" })).toBeInTheDocument();
  });
});

const edge = (id: string, type: string, from: string, to: string, state: RelationshipEdge["state"] = "confirmed"): RelationshipEdge => ({
  edge_id: id, tenant: "t", type, from_concept_id: from, to_concept_id: to, state, confidence: 1, created_at: T, updated_at: T,
});
const peer = (id: string, name: string) => ({ concept_id: id, tenant: "t", name, state: "confirmed" as const, aliases: [], updated_at: T });
const item = (e: RelationshipEdge, p: ReturnType<typeof peer>): HierarchyItem => ({ edgeId: e.edge_id, state: e.state, peer: p, edge: e });

const TYPES = ["broader", "depends_on", "related_to"];
function sections(overrides: Partial<React.ComponentProps<typeof RelationshipSections>> = {}) {
  const up = item(edge("e1", "broader", "c1", "rt"), peer("rt", "Real-time payment"));
  const dep = item(edge("e2", "depends_on", "c1", "net", "candidate"), peer("net", "Interac network"));
  render(
    <RelationshipSections
      conceptId="c1"
      broader={[up]}
      narrower={[]}
      related={[{ type: "depends_on", items: [dep] }]}
      hasBroaderType
      types={TYPES}
      {...overrides}
    />,
  );
}
const rowMenu = (name: string) => menuOf(`Actions for the relationship with ${name}`);

describe("RelationshipSections", () => {
  it("demotes, flips and removes a broader row", async () => {
    sections();
    await rowMenu("Real-time payment");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Demote" }));
    await waitFor(() => expect(calls()).toHaveLength(1));
    await rowMenu("Real-time payment");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Flip direction" }));
    await waitFor(() => expect(calls()).toHaveLength(2));
    await rowMenu("Real-time payment");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Remove" }));
    await waitFor(() => expect(calls()).toHaveLength(3));
    expect(calls()).toEqual([
      ["POST", "edges/e1/demote", { reason: "admin review" }],
      ["PATCH", "edges/e1", { from_concept_id: "rt", to_concept_id: "c1", reason: "admin edit" }],
      ["DELETE", "edges/e1", { reason: "admin review" }],
    ]);
  });

  it("promotes a candidate relationship and re-types it as broader or narrower", async () => {
    sections();
    await rowMenu("Interac network");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Promote" }));
    await waitFor(() => expect(calls()).toHaveLength(1));
    await rowMenu("Interac network");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Make Interac network broader" }));
    await waitFor(() => expect(calls()).toHaveLength(2));
    await rowMenu("Interac network");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Make Interac network narrower" }));
    await waitFor(() => expect(calls()).toHaveLength(3));
    expect(calls()).toEqual([
      ["POST", "edges/e2/promote", { reason: "admin review" }],
      ["PATCH", "edges/e2", { type: "broader", from_concept_id: "c1", to_concept_id: "net", reason: "admin edit" }],
      ["PATCH", "edges/e2", { type: "broader", from_concept_id: "net", to_concept_id: "c1", reason: "admin edit" }],
    ]);
  });

  it("changes a relationship's type from a dialog that leaves out the current type", async () => {
    sections();
    await rowMenu("Interac network");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Change type…" }));
    expect(await screen.findByText(/This relationship is now “depends_on”/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
    expect(calls()).toEqual([["PATCH", "edges/e2", { type: "broader", reason: "admin edit" }]]);
  });

  it("doesn't offer make-broader or make-narrower without a broader type", async () => {
    sections({ hasBroaderType: false, types: ["depends_on"] });
    await rowMenu("Interac network");
    await screen.findByRole("menuitem", { name: "Change type…" });
    expect(screen.queryByRole("menuitem", { name: /Make .* broader/ })).toBeNull();
  });
});
