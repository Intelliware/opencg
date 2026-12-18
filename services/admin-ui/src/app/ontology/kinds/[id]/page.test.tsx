import { render, screen } from "@testing-library/react";
import type { ConceptKind } from "@opencg/shared";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ getKind: vi.fn(), listKinds: vi.fn(), listConceptsByKind: vi.fn() }));
vi.mock("@/lib/api", () => api);
vi.mock("@/lib/auth/config", () => ({ authMode: () => "none" }));
vi.mock("@/lib/auth/request", () => ({ currentSession: async () => null }));
vi.mock("../../OntologyConceptPanel", () => ({ OntologyConceptPanel: () => null }));
vi.mock("../../sections", () => ({ LineageSection: () => <p>lineage stub</p>, LineageSkeleton: () => <p>loading</p> }));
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

const { default: KindPage } = await import("./page");

const T = "2026-12-01T00:00:00Z";
const kind = (id: string, name: string, extra: Partial<ConceptKind> = {}): ConceptKind => ({
  kind_id: id, tenant: "t", name, definition: `${name} definition`, aliases: ["alt"], origin: "induced", state: "confirmed", created_at: T, updated_at: T, ...extra,
});
const show = async (searchParams: Record<string, string> = {}) =>
  render(await KindPage({ params: Promise.resolve({ id: "rail" }), searchParams: Promise.resolve(searchParams) }));

beforeEach(() => {
  vi.resetAllMocks();
  api.getKind.mockResolvedValue({ status: "ok", data: kind("rail", "Payment rail", { parent_kind_id: "product" }) });
  api.listKinds.mockResolvedValue({
    status: "ok",
    data: { items: [kind("product", "Product"), kind("rail", "Payment rail", { parent_kind_id: "product" }), kind("wire", "Wire", { parent_kind_id: "rail" })], total: 3 },
  });
  api.listConceptsByKind.mockResolvedValue({ status: "ok", data: { items: [], total: 0, has_more: false } });
});

describe("/ontology/kinds/[id]", () => {
  it("renders the sections in order, with breadcrumbs through the parent chain", async () => {
    await show();
    expect(screen.getByRole("heading", { level: 1, name: "Payment rail" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: /breadcrumb/i })).toHaveTextContent("OntologyProductPayment rail");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Definition", "Narrower kinds", "Concepts of this kind", "Lineage",
    ]);
    expect(screen.getByRole("link", { name: /Wire/ })).toHaveAttribute("href", "/ontology/kinds/wire");
    expect(screen.getByText("No concepts to show for this kind")).toBeInTheDocument();
    // A confirmed kind has no Confirm or Reject, and every kind has the menu.
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    expect(screen.getByRole("button", { name: "More actions for Payment rail" })).toBeInTheDocument();
  });

  it("makes a kind whose parent is hidden a top-level one", async () => {
    api.listKinds.mockResolvedValue({ status: "ok", data: { items: [kind("rail", "Payment rail", { parent_kind_id: "product" })], total: 1 } });
    await show();
    expect(screen.getByRole("navigation", { name: /breadcrumb/i })).toHaveTextContent("OntologyPayment rail");
  });

  it("renders Candidate aliases only when the response has candidate_aliases", async () => {
    await show();
    expect(screen.queryByRole("heading", { name: "Candidate aliases" })).toBeNull();
  });

  it("shows candidate aliases for a writer, with an empty list as 'to show'", async () => {
    api.getKind.mockResolvedValue({ status: "ok", data: kind("rail", "Payment rail", { candidate_aliases: [{ label_id: "l1", value: "rails" }] }) });
    const { unmount } = await show();
    expect(screen.getByRole("heading", { name: "Candidate aliases" })).toBeInTheDocument();
    expect(screen.getByText("rails")).toBeInTheDocument();
    unmount();
    api.getKind.mockResolvedValue({ status: "ok", data: kind("rail", "Payment rail", { candidate_aliases: [] }) });
    await show();
    expect(screen.getByText("No candidate aliases to show")).toBeInTheDocument();
  });

  it("is the not-found state for a missing or hidden kind", async () => {
    api.getKind.mockResolvedValue({ status: "missing" });
    await expect(show()).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("shows PolicyUnavailable on an outage", async () => {
    api.getKind.mockResolvedValue({ status: "policy_unavailable" });
    await show();
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
