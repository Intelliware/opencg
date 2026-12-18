import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ConceptLink } from "@opencg/shared";
import { beforeEach, describe, expect, it, vi } from "vitest";

const nav = vi.hoisted(() => ({ refresh: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => nav }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), message: vi.fn() } }));

const { ConceptLinks } = await import("./LinkActions");
const { runPageAction } = await import("@/lib/page-actions");

const fetchMock = vi.fn<typeof fetch>();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const calls = () => fetchMock.mock.calls.map(([url, init]) => [init?.method, String(url).replace("/api/proxy/", ""), init?.body ? JSON.parse(String(init.body)) : undefined]);

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => json({}));
  nav.refresh.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

const T = "2026-12-01T00:00:00Z";
const link = (id: string, state: ConceptLink["state"], extra: Partial<ConceptLink> = {}): ConceptLink => ({
  link_id: id, tenant: "t", concept_id: "c1", link_type: "documented_in", entity_id: "e1", origin: "manual", state, evidence_entity_ids: [], created_at: T, updated_at: T, ...extra,
});
const props = {
  conceptId: "c1",
  targets: { e1: { title: "Runbook", source_uri: "payments/runbook.md" } },
  linkTypes: [{ name: "documented_in", description: "" }, { name: "mentioned_in", description: "" }],
  shortlist: [{ entity_id: "e1", title: "Runbook", source_uri: "payments/runbook.md" }],
};

describe("ConceptLinks", () => {
  it("says there are no links to show, and still offers Add link", () => {
    render(<ConceptLinks {...props} links={[]} />);
    expect(screen.getByText("No links to show")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add link" })).toBeInTheDocument();
  });

  it("creates a link from the lineage shortlist", async () => {
    render(<ConceptLinks {...props} links={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Add link" }));
    fireEvent.click(await screen.findByLabelText(/Runbook/));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
    expect(calls()).toEqual([["POST", "graph/concepts/c1/links", { link_type: "documented_in", entity_id: "e1", target_iri: null, label: null }]]);
  });

  it("opens Add link from the palette's page action", async () => {
    render(<ConceptLinks {...props} links={[]} />);
    runPageAction("concept-add-link");
    expect(await screen.findByRole("dialog", { name: "Add a link" })).toBeInTheDocument();
  });

  it("shows a 409 inline and keeps the dialog open", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "duplicate" }, 409));
    render(<ConceptLinks {...props} links={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Add link" }));
    fireEvent.click(await screen.findByLabelText(/Runbook/));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("A link of this type to this target already exists.")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Add a link" })).toBeInTheDocument();
    expect(nav.refresh).not.toHaveBeenCalled();
  });

  it("shows a 422 inline", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "exactly one of entity_id and target_iri is required" }, 422));
    render(<ConceptLinks {...props} links={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Add link" }));
    fireEvent.click(await screen.findByLabelText(/Runbook/));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("exactly one of entity_id and target_iri is required");
  });

  it("edits a link through PATCH /links/{id}", async () => {
    render(<ConceptLinks {...props} links={[link("l1", "confirmed")]} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit link documented_in" }));
    fireEvent.change(await screen.findByLabelText(/Label/), { target: { value: "Runbook" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
    expect(calls()).toEqual([["PATCH", "graph/links/l1", { link_type: "documented_in", entity_id: "e1", target_iri: null, label: "Runbook", reason: "admin edit" }]]);
  });

  it("promotes a candidate, demotes a confirmed link and removes one after a confirm", async () => {
    render(<ConceptLinks {...props} links={[link("l1", "candidate"), link("l2", "confirmed", { link_type: "mentioned_in" })]} />);
    fireEvent.click(screen.getByRole("button", { name: "Promote link documented_in" }));
    await waitFor(() => expect(calls()).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "Demote link mentioned_in" }));
    await waitFor(() => expect(calls()).toHaveLength(2));
    fireEvent.click(screen.getByRole("button", { name: "Remove link mentioned_in" }));
    expect(calls()).toHaveLength(2);
    fireEvent.click(await screen.findByRole("button", { name: "Remove link" }));
    await waitFor(() => expect(calls()).toHaveLength(3));
    expect(calls()).toEqual([
      ["POST", "graph/links/l1/promote", { reason: "admin review" }],
      ["POST", "graph/links/l2/demote", { reason: "admin review" }],
      ["DELETE", "graph/links/l2", { reason: "admin review" }],
    ]);
  });

  it("rejects a candidate link with a DELETE after a confirm", async () => {
    render(<ConceptLinks {...props} links={[link("l1", "candidate")]} />);
    fireEvent.click(screen.getByRole("button", { name: "Reject link documented_in" }));
    fireEvent.click(await screen.findByRole("button", { name: "Remove link" }));
    await waitFor(() => expect(calls()).toEqual([["DELETE", "graph/links/l1", { reason: "admin review" }]]));
  });
});
