import { beforeEach, describe, expect, it, vi } from "vitest";

const { toast } = vi.hoisted(() => ({ toast: { success: vi.fn(), error: vi.fn(), message: vi.fn() } }));
vi.mock("sonner", () => ({ toast }));

const oc = await import("./ontology-client");

const fetchMock = vi.fn<typeof fetch>();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => json({}));
  toast.success.mockReset();
  toast.error.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

/** The one request the call made: [url, method, parsed body]. */
function sent(): [string, string | undefined, unknown] {
  expect(fetchMock).toHaveBeenCalledOnce();
  const [url, init] = fetchMock.mock.calls[0];
  return [String(url), init?.method, init?.body ? JSON.parse(String(init.body)) : undefined];
}

describe("kind writes", () => {
  it.each([
    ["confirm", () => oc.confirmKind("k1"), "kinds/k1/promote", "POST", { reason: "admin review" }],
    ["reject", () => oc.rejectKind("k1"), "kinds/k1", "DELETE", { reason: "admin review" }],
    ["rename", () => oc.patchKind("k1", { name: "Rail" }), "kinds/k1", "PATCH", { name: "Rail", reason: "admin edit" }],
    ["edit definition", () => oc.patchKind("k1", { definition: "Moves money" }), "kinds/k1", "PATCH", { definition: "Moves money", reason: "admin edit" }],
    ["change parent", () => oc.patchKind("k1", { parent_kind_id: "p" }), "kinds/k1", "PATCH", { parent_kind_id: "p", reason: "admin edit" }],
    ["clear parent", () => oc.patchKind("k1", { parent_kind_id: null }), "kinds/k1", "PATCH", { parent_kind_id: null, reason: "admin edit" }],
    ["merge", () => oc.mergeKind("k1", "k2"), "kinds/merge", "POST", { into_id: "k2", from_ids: ["k1"], reason: "admin merge" }],
    ["promote alias", () => oc.promoteAlias("k1", "l1"), "kinds/k1/aliases/l1/promote", "POST", { reason: "admin review" }],
    ["reject alias", () => oc.rejectAlias("k1", "l1"), "kinds/k1/aliases/l1", "DELETE", { reason: "admin review" }],
  ])("%s sends the right method, path and body", async (_name, call, path, method, body) => {
    const result = await call();
    expect(result.ok).toBe(true);
    expect(sent()).toEqual([`/api/proxy/graph/${path}`, method, body]);
  });
});

describe("concept and relationship writes", () => {
  it.each([
    ["assign a kind", () => oc.setConceptKind("c1", "k1"), "concepts/c1", "PATCH", { kind_id: "k1", reason: "admin edit" }],
    ["clear the kind", () => oc.setConceptKind("c1", null), "concepts/c1", "PATCH", { kind_id: null, reason: "admin edit" }],
    ["edit definition and aliases", () => oc.editConcept("c1", { description: "d", aliases: ["a"] }), "concepts/c1", "PATCH", { description: "d", aliases: ["a"], reason: "admin edit" }],
    ["promote", () => oc.transitionConcept("c1", "promote"), "concepts/c1/promote", "POST", { reason: "admin review" }],
    ["demote", () => oc.transitionConcept("c1", "demote"), "concepts/c1/demote", "POST", { reason: "admin review" }],
    ["tombstone", () => oc.tombstoneConcept("c1"), "concepts/c1", "DELETE", { reason: "admin review" }],
    ["promote an edge", () => oc.transitionEdge("e1", "promote"), "edges/e1/promote", "POST", { reason: "admin review" }],
    ["demote an edge", () => oc.transitionEdge("e1", "demote"), "edges/e1/demote", "POST", { reason: "admin review" }],
    ["remove an edge", () => oc.removeEdge("e1"), "edges/e1", "DELETE", { reason: "admin review" }],
    ["re-type an edge", () => oc.patchEdge("e1", { type: "broader" }), "edges/e1", "PATCH", { type: "broader", reason: "admin edit" }],
    ["flip an edge", () => oc.patchEdge("e1", { from_concept_id: "b", to_concept_id: "a" }), "edges/e1", "PATCH", { from_concept_id: "b", to_concept_id: "a", reason: "admin edit" }],
  ])("%s sends the right method, path and body", async (_name, call, path, method, body) => {
    expect((await call()).ok).toBe(true);
    expect(sent()).toEqual([`/api/proxy/graph/${path}`, method, body]);
  });
});

describe("link writes", () => {
  const link = { link_type: "documented_in", entity_id: "e1", target_iri: null, label: null };
  it.each([
    ["create", () => oc.createLink("c1", link), "concepts/c1/links", "POST", link],
    ["edit", () => oc.editLink("l1", link), "links/l1", "PATCH", { ...link, reason: "admin edit" }],
    ["promote", () => oc.transitionLink("l1", "promote"), "links/l1/promote", "POST", { reason: "admin review" }],
    ["demote", () => oc.transitionLink("l1", "demote"), "links/l1/demote", "POST", { reason: "admin review" }],
    ["remove", () => oc.removeLink("l1"), "links/l1", "DELETE", { reason: "admin review" }],
  ])("%s sends the right method, path and body", async (_name, call, path, method, body) => {
    expect((await call()).ok).toBe(true);
    expect(sent()).toEqual([`/api/proxy/graph/${path}`, method, body]);
  });

  it("returns a 409 and a 422 inline, without a toast", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "duplicate" }, 409));
    expect(await oc.createLink("c1", link)).toMatchObject({ ok: false, status: 409, missing: false });
    fetchMock.mockResolvedValueOnce(json({ detail: "exactly one of entity_id and target_iri is required" }, 422));
    expect(await oc.editLink("l1", link)).toMatchObject({ ok: false, status: 422, message: "exactly one of entity_id and target_iri is required" });
    expect(toast.error).not.toHaveBeenCalled();
  });
});

describe("failures", () => {
  it("says a 404 the same way for a hidden item and a missing one", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "kind k1 not found" }, 404));
    const result = await oc.confirmKind("k1");
    expect(result).toEqual({ ok: false, status: 404, message: "This kind no longer exists.", missing: true });
    expect(toast.error).toHaveBeenCalledWith("This kind no longer exists.");
  });

  it("toasts the pipeline's message for another failure", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "name already used" }, 409));
    expect(await oc.confirmKind("k1")).toMatchObject({ ok: false, status: 409, message: "name already used" });
    expect(toast.error).toHaveBeenCalledWith("name already used");
  });

  it("names the denied action from the proxy's wording", async () => {
    fetchMock.mockResolvedValueOnce(json({ action: "confirm this kind" }, 403));
    const result = await oc.confirmKind("k1");
    expect(result).toMatchObject({ ok: false, status: 403 });
    expect(result.ok ? "" : result.message).toContain("confirm this kind");
  });
});

describe("fetchLineage", () => {
  it("reads through the proxy and returns the rows", async () => {
    fetchMock.mockResolvedValueOnce(json({ items: [{ provenance_id: 1 }], total: 1 }));
    expect(await oc.fetchLineage("kind_label", "l 1")).toEqual([{ provenance_id: 1 }]);
    expect(String(fetchMock.mock.calls[0][0])).toBe("/api/proxy/graph/lineage/kind_label/l%201");
  });

  it("reads a 404 as no rows and throws on another failure", async () => {
    fetchMock.mockResolvedValueOnce(json({}, 404));
    expect(await oc.fetchLineage("link", "l1")).toEqual([]);
    fetchMock.mockResolvedValueOnce(json({}, 500));
    await expect(oc.fetchLineage("link", "l1")).rejects.toThrow();
  });
});
