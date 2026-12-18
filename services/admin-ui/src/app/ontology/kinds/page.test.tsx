import { render, screen } from "@testing-library/react";
import type { ConceptKind } from "@opencg/shared";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ listKinds: vi.fn(), listConceptsByKind: vi.fn() }));
vi.mock("@/lib/api", () => api);
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {}, push: () => {} }) }));
vi.mock("@/lib/concept-panel", () => ({
  ConceptPanelProvider: ({ children }: { children: React.ReactNode }) => children,
  useConceptPanel: () => ({}),
}));

const { default: KindsPage } = await import("./page");

const T = "2026-12-01T00:00:00Z";
const kind = (id: string, name: string, extra: Partial<ConceptKind> = {}): ConceptKind => ({
  kind_id: id, tenant: "t", name, aliases: [], origin: "induced", state: "candidate", created_at: T, updated_at: T, ...extra,
});
const show = async (params: Record<string, string> = {}) => render(await KindsPage({ searchParams: Promise.resolve(params) }));

beforeEach(() => {
  vi.resetAllMocks();
  api.listKinds.mockResolvedValue({ status: "ok", data: { items: [kind("k1", "Regulatory control"), kind("k2", "Wire")], total: 2 } });
  api.listConceptsByKind.mockResolvedValue({ status: "ok", data: { items: [{ concept_id: "c1", name: "OSFI B-13" }], total: 1 } });
});

describe("/ontology/kinds", () => {
  it("defaults to candidates and reads three examples per kind", async () => {
    await show();
    expect(api.listKinds).toHaveBeenCalledWith("candidate");
    expect(api.listConceptsByKind).toHaveBeenCalledWith({ kindId: "k1", limit: 3 });
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.getAllByText("OSFI B-13")).toHaveLength(2);
    expect(screen.getByRole("link", { name: "Candidates" })).toHaveAttribute("aria-current", "page");
  });

  it("offers Confirmed and All as links", async () => {
    await show({ state: "all" });
    expect(api.listKinds).toHaveBeenCalledWith("confirmed,candidate");
    expect(screen.getByRole("link", { name: "Confirmed" })).toHaveAttribute("href", "/ontology/kinds?state=confirmed");
    expect(screen.getByRole("link", { name: "Candidates" })).toHaveAttribute("href", "/ontology/kinds");
  });

  it("does not render a candidate-alias section for a response without candidate_aliases", async () => {
    await show();
    expect(screen.queryByText(/Candidate aliases/i)).toBeNull();
  });

  it("filters by name, and says 'No kinds to show' when nothing matches", async () => {
    await show({ q: "zzz" });
    expect(screen.getByText("No kinds to show")).toBeInTheDocument();
    expect(screen.getByLabelText("Find a kind")).toHaveAttribute("data-page-search");
  });

  it("shows PolicyUnavailable on an outage", async () => {
    api.listKinds.mockResolvedValue({ status: "policy_unavailable" });
    await show();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText("No kinds to show")).toBeNull();
  });
});
