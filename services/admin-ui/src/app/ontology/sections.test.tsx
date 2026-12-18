import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ getLineage: vi.fn(), getConceptLinks: vi.fn(), getEntity: vi.fn() }));
vi.mock("@/lib/api", () => api);
vi.mock("@/lib/concept-panel", () => ({ useConceptPanel: () => ({}) }));

import { LineageSection, LinksSection } from "./sections";

const T = "2026-12-01T00:00:00Z";
const link = (id: string, over = {}) => ({
  link_id: id, tenant: "t", concept_id: "c1", link_type: "documented_in", entity_id: "e1", origin: "manual", state: "confirmed", evidence_entity_ids: [], created_at: T, updated_at: T, ...over,
});

beforeEach(() => vi.resetAllMocks());

describe("LineageSection", () => {
  it("renders the rows it was given, and says 'No lineage to show' for none", async () => {
    api.getLineage.mockResolvedValue({ status: "ok", data: { items: [], total: 0 } });
    render(await LineageSection({ targetKind: "concept", id: "c1" }));
    expect(screen.getByText("No lineage to show")).toBeInTheDocument();
    expect(api.getLineage).toHaveBeenCalledWith("concept", "c1");
  });

  it("shows PolicyUnavailable on an outage, not the empty text", async () => {
    api.getLineage.mockResolvedValue({ status: "policy_unavailable" });
    render(await LineageSection({ targetKind: "kind", id: "k1" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText("No lineage to show")).toBeNull();
  });
});

describe("LinksSection", () => {
  it("groups links by type and resolves each entity target to its document", async () => {
    api.getConceptLinks.mockResolvedValue({
      status: "ok",
      data: { items: [link("l1"), link("l2", { link_type: "mentioned_in", entity_id: null, target_iri: "https://example.com/x", label: "Example" })], total: 2 },
    });
    api.getEntity.mockResolvedValue({ entity_id: "e1", title: "Runbook", source_uri: "git://r/runbook.md" });
    render(await LinksSection({ id: "c1" }));
    expect(screen.getByRole("heading", { name: "documented_in" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "mentioned_in" })).toBeInTheDocument();
    expect(screen.getByText("Runbook")).toBeInTheDocument();
    expect(api.getEntity).toHaveBeenCalledTimes(1);
  });

  it("says 'No links to show' for none, and PolicyUnavailable on an outage", async () => {
    api.getConceptLinks.mockResolvedValue({ status: "missing" });
    const { unmount } = render(await LinksSection({ id: "c1" }));
    expect(screen.getByText("No links to show")).toBeInTheDocument();
    unmount();
    api.getConceptLinks.mockResolvedValue({ status: "policy_unavailable" });
    render(await LinksSection({ id: "c1" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
