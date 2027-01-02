import { render, screen } from "@testing-library/react";
import type { ConceptDetail, ConceptKind, Neighbour } from "@opencg/shared";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PolicyUnavailableError } from "@/lib/policy";

const api = vi.hoisted(() => ({ getGraphConcept: vi.fn(), listKinds: vi.fn(), listGraphVocabulary: vi.fn() }));
vi.mock("@/lib/api", () => api);
vi.mock("@/lib/auth/config", () => ({ authMode: () => "none" }));
vi.mock("@/lib/auth/request", () => ({ currentSession: async () => null }));
vi.mock("../../OntologyConceptPanel", () => ({ OntologyConceptPanel: () => null }));
vi.mock("../../sections", () => ({
  LineageSection: () => <p>lineage stub</p>,
  LineageSkeleton: () => <p>lineage loading</p>,
  LinksSection: () => <p>links stub</p>,
}));
vi.mock("@/lib/concept-panel", () => ({
  ConceptPanelProvider: ({ children }: { children: React.ReactNode }) => children,
  useConceptPanel: () => ({}),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: () => {}, push: () => {} }),
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

const { default: ConceptPage, generateMetadata } = await import("./page");

const T = "2026-12-01T00:00:00Z";
const kind = (id: string, name: string, parent: string | null = null): ConceptKind => ({
  kind_id: id, tenant: "t", name, aliases: [], parent_kind_id: parent, origin: "induced", state: "confirmed", created_at: T, updated_at: T,
});
const peer = (id: string, name: string) => ({ concept_id: id, tenant: "t", name, state: "confirmed" as const, aliases: [], updated_at: T });
const neighbour = (type: string, from: string, to: string, peerId: string, peerName: string): Neighbour => ({
  edge: { edge_id: `e-${peerId}`, tenant: "t", type, from_concept_id: from, to_concept_id: to, state: "confirmed", confidence: 1, created_at: T, updated_at: T },
  peer: peer(peerId, peerName),
  evidence_entity_ids: [],
  evidence: [],
});
const full: ConceptDetail = {
  concept_id: "c1", tenant: "t", name: "Interac e-Transfer", dedupe_key: "x", state: "confirmed", aliases: ["e-Transfer"],
  description: "Real-time transfers.", kind_id: "rail", created_at: T, updated_at: T,
  neighbours_confirmed: [neighbour("broader", "c1", "rt", "rt", "Real-time payment"), neighbour("depends_on", "c1", "net", "net", "Interac network")],
  neighbours_candidate: [],
};
const kinds = [kind("product", "Product"), kind("rail", "Payment rail", "product")];

const show = async (id = "c1") => render(await ConceptPage({ params: Promise.resolve({ id }) }));

beforeEach(() => {
  vi.resetAllMocks();
  api.getGraphConcept.mockResolvedValue(full);
  api.listKinds.mockResolvedValue({ status: "ok", data: { items: kinds, total: 2 } });
  api.listGraphVocabulary.mockResolvedValue([{ name: "broader" }, { name: "depends_on" }]);
});

describe("/ontology/concepts/[id]", () => {
  it("renders a full concept: header with the kind trail, every section in order, lineage last", async () => {
    await show();
    expect(screen.getByRole("heading", { level: 1, name: "Interac e-Transfer" })).toBeInTheDocument();
    expect(screen.getByText("Payment rail · Confirmed")).toBeInTheDocument();
    const crumbs = screen.getByRole("navigation", { name: /breadcrumb/i });
    expect(crumbs).toHaveTextContent("OntologyProductPayment railInterac e-Transfer");
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual(["Definition", "Broader and narrower", "Related", "Links", "Lineage"]);
    expect(screen.getByText("Real-time payment")).toBeInTheDocument();
    expect(screen.getByText("Interac network")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in map" })).toHaveAttribute("href", "/graph?tab=map&focus=c1");
    // The editing actions show for every role (design D10): a reader learns from the 403.
    for (const name of ["Assign kind", "Edit", "More actions for Interac e-Transfer", "Actions for the relationship with Real-time payment"]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
  });

  it("reads a partial view: a hidden kind reads as unkinded, with no breadcrumb beyond Ontology", async () => {
    api.listKinds.mockResolvedValue({ status: "ok", data: { items: [], total: 0 } });
    api.getGraphConcept.mockResolvedValue({ ...full, description: null, neighbours_confirmed: [] });
    await show();
    expect(screen.getByText("No kind · Confirmed")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: /breadcrumb/i })).toHaveTextContent("OntologyInterac e-Transfer");
    expect(screen.getByText("No definition to show")).toBeInTheDocument();
    expect(screen.getByText("No related concepts to show")).toBeInTheDocument();
  });

  it("leaves out Broader and narrower when the vocabulary has no broader type", async () => {
    api.listGraphVocabulary.mockResolvedValue([{ name: "depends_on" }]);
    await show();
    expect(screen.queryByRole("heading", { name: "Broader and narrower" })).toBeNull();
  });

  it("is the not-found state for a missing or hidden concept, naming nothing", async () => {
    api.getGraphConcept.mockResolvedValue(null);
    await expect(show("gone")).rejects.toThrow("NEXT_NOT_FOUND");
    await expect(generateMetadata({ params: Promise.resolve({ id: "gone" }) })).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("titles the tab with the concept's name", async () => {
    expect(await generateMetadata({ params: Promise.resolve({ id: "c1" }) })).toEqual({ title: "Interac e-Transfer" });
  });

  it("shows PolicyUnavailable in place of the body on an outage", async () => {
    api.getGraphConcept.mockRejectedValue(new PolicyUnavailableError());
    await show();
    expect(screen.getByRole("alert")).toHaveTextContent("Access policy unavailable.");
    expect(screen.queryByText("Definition")).toBeNull();
  });
});
