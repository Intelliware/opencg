import { render, screen, within } from "@testing-library/react";
import type { ConceptKind, ConceptListItem } from "@opencg/shared";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ listKinds: vi.fn(), listConceptsByKind: vi.fn() }));
vi.mock("@/lib/api", () => api);
vi.mock("@/lib/auth/config", () => ({ authMode: () => "none" }));
vi.mock("@/lib/auth/request", () => ({ currentSession: async () => null }));
vi.mock("./OntologyConceptPanel", () => ({ OntologyConceptPanel: () => null }));
vi.mock("@/lib/concept-panel", () => ({
  ConceptPanelProvider: ({ children }: { children: React.ReactNode }) => children,
  useConceptPanel: () => ({ open: () => {} }),
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

const { default: OntologyPage } = await import("./page");
const { ontologyHref } = await import("@/lib/ontology");

const T = "2026-12-01T00:00:00Z";
const kind = (id: string, name: string, parent: string | null = null, state: ConceptKind["state"] = "confirmed"): ConceptKind => ({
  kind_id: id, tenant: "t", name, definition: `${name} definition`, aliases: [], parent_kind_id: parent, origin: "induced", state, created_at: T, updated_at: T,
});
const concept = (id: string, name: string, kind_id: string | null = null): ConceptListItem => ({
  concept_id: id, tenant: "t", name, state: "confirmed", aliases: ["alias-" + id], kind_id, updated_at: T,
});
const kinds = [kind("product", "Product"), kind("rail", "Payment rail", "product"), kind("reg", "Regulatory control", null, "candidate")];

async function show(params: Record<string, string> = {}) {
  render(await OntologyPage({ searchParams: Promise.resolve(params) }));
}

beforeEach(() => {
  vi.resetAllMocks();
  api.listKinds.mockResolvedValue({ status: "ok", data: { items: kinds, total: 3 } });
  api.listConceptsByKind.mockResolvedValue({ status: "ok", data: { items: [concept("c1", "Interac e-Transfer", "rail")], total: 1, has_more: false } });
});

describe("/ontology", () => {
  it("shows the kind directory with the tree and no concept read when no kind is selected", async () => {
    await show();
    expect(screen.getByRole("heading", { level: 1, name: "Ontology" })).toBeInTheDocument();
    expect(screen.getAllByRole("navigation", { name: "Kinds" }).length).toBeGreaterThan(0);
    expect(screen.getByRole("heading", { name: "Kinds" })).toBeInTheDocument();
    expect(screen.getByText("Product definition")).toBeInTheDocument();
    expect(api.listConceptsByKind).not.toHaveBeenCalled();
  });

  it("lists the selected kind's concepts, reading its id, the default states and the first page", async () => {
    await show({ kind: "rail" });
    expect(api.listConceptsByKind).toHaveBeenCalledWith({ kindId: "rail", unkinded: false, search: undefined, state: "confirmed,candidate", limit: 50, offset: 0 });
    expect(screen.getByRole("heading", { name: "Payment rail" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Interac e-Transfer/ })).toHaveAttribute("href", "/ontology/concepts/c1");
    expect(screen.getAllByRole("link", { name: "Payment rail" }).some((l) => l.getAttribute("aria-current") === "page")).toBe(true);
  });

  it("reads unkinded concepts for kind=unkinded", async () => {
    await show({ kind: "unkinded" });
    expect(api.listConceptsByKind).toHaveBeenCalledWith(expect.objectContaining({ kindId: undefined, unkinded: true }));
    expect(screen.getByRole("heading", { name: "Unkinded" })).toBeInTheDocument();
  });

  it("groups search results under kind headings, in tree order, with Unkinded last", async () => {
    api.listConceptsByKind.mockResolvedValue({
      status: "ok",
      data: { items: [concept("c3", "Loose", null), concept("c2", "Lynx", "rail"), concept("c1", "Card", "product")], total: 3, has_more: false },
    });
    await show({ q: "l" });
    expect(api.listConceptsByKind).toHaveBeenCalledWith(expect.objectContaining({ search: "l", kindId: undefined }));
    const groups = screen.getAllByRole("region").map((r) => r.getAttribute("aria-label"));
    expect(groups).toEqual(["Product", "Payment rail", "Unkinded"]);
    expect(within(screen.getByRole("region", { name: "Unkinded" })).getByText("Loose")).toBeInTheDocument();
  });

  it("pages with has_more and offset, with no total", async () => {
    api.listConceptsByKind.mockResolvedValue({ status: "ok", data: { items: [concept("c1", "A", "rail")], total: 51, has_more: true } });
    await show({ kind: "rail", offset: "50", state: "candidate" });
    expect(api.listConceptsByKind).toHaveBeenCalledWith(expect.objectContaining({ offset: 50, state: "candidate" }));
    expect(screen.getByRole("link", { name: "Next page ›" })).toHaveAttribute("href", "/ontology?kind=rail&state=candidate&offset=100");
    expect(screen.getByRole("link", { name: "‹ Previous page" })).toHaveAttribute("href", "/ontology?kind=rail&state=candidate");
    expect(screen.queryByText(/\btotal\b|\bof 51\b/i)).toBeNull();
  });

  it("ignores a state it doesn't know", async () => {
    await show({ kind: "rail", state: "tombstoned" });
    expect(api.listConceptsByKind).toHaveBeenCalledWith(expect.objectContaining({ state: "confirmed,candidate" }));
  });

  it("uses wording true for a reader who can't see everything when there is nothing to show", async () => {
    api.listConceptsByKind.mockResolvedValue({ status: "ok", data: { items: [], total: 0, has_more: false } });
    await show({ kind: "rail" });
    expect(screen.getByText("No concepts to show for this kind")).toBeInTheDocument();
  });

  it("answers a kind this caller can't see like a missing one", async () => {
    await expect(show({ kind: "hidden" })).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("shows PolicyUnavailable, not an empty list, when the kinds read hits an outage", async () => {
    api.listKinds.mockResolvedValue({ status: "policy_unavailable" });
    await show();
    expect(screen.getByRole("alert")).toHaveTextContent("Access policy unavailable.");
    expect(screen.queryByText(/No kinds to show/)).toBeNull();
  });

  it("shows PolicyUnavailable when the concepts read hits an outage", async () => {
    api.listConceptsByKind.mockResolvedValue({ status: "policy_unavailable" });
    await show({ kind: "rail" });
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText(/No concepts to show/)).toBeNull();
  });

  it("marks its search field for the / shortcut and carries no review count", async () => {
    await show();
    expect(screen.getAllByLabelText("Find in ontology")[0]).toHaveAttribute("data-page-search");
    expect(screen.getByRole("link", { name: "Review kinds" })).toBeInTheDocument();
  });
});

describe("ontologyHref", () => {
  it("keeps defaults out of the URL", () => {
    expect(ontologyHref({})).toBe("/ontology");
    expect(ontologyHref({ q: "a b", state: "confirmed,candidate", offset: 0 })).toBe("/ontology?q=a+b");
  });
});
