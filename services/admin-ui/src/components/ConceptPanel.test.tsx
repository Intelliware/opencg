import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { router, toast, panel } = vi.hoisted(() => ({
  router: { refresh: vi.fn(), push: vi.fn() },
  toast: { success: vi.fn(), error: vi.fn() },
  panel: {
    conceptId: "ledger" as string | null,
    canGoBack: false,
    open: vi.fn(),
    swap: vi.fn(),
    back: vi.fn(),
    close: vi.fn(),
    detachHistory: vi.fn(),
    opener: () => null,
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/lib/concept-panel", () => ({ useConceptPanel: () => panel }));

import { ConceptPanel } from "./ConceptPanel";

const T = "2026-12-01T00:00:00Z";
const ledger = {
  concept_id: "ledger",
  tenant: "t",
  name: "Ledger",
  dedupe_key: "ledger",
  state: "candidate",
  aliases: ["GL"],
  description: "The book of accounts.",
  extractor_version: "text-extractor/v2/gemma4:31b",
  created_at: T,
  updated_at: T,
  sources: [
    { entity_id: "chunk-1", title: "Handbook (chunk 1)", document_id: "handbook", document_title: "Handbook" },
    { entity_id: "chunk-9", title: "Memo", document_id: "memo", document_title: "Memo" },
  ],
  neighbours_confirmed: [
    {
      edge: { edge_id: "e1", tenant: "t", type: "uses", from_concept_id: "ledger", to_concept_id: "gl", state: "confirmed", confidence: 0.9, created_at: T, updated_at: T },
      peer: { concept_id: "gl", tenant: "t", name: "General ledger", state: "confirmed", aliases: [], updated_at: T },
      evidence_entity_ids: ["chunk-1"],
      evidence: [{ entity_id: "chunk-1", document_id: "handbook", document_title: "Handbook", span: "the ledger uses the GL" }],
    },
  ],
  neighbours_candidate: [],
};
const handbook = {
  entity_id: "handbook",
  title: "Handbook",
  source_uri: "git://repo/handbook.md",
  description: "How the books are kept.",
  metadata: { description_source: "first_paragraph" },
  understanding: "A guide to bookkeeping.",
  understanding_meta: { model: "m", provider: "p", generated_at: T, prompt_version: "v1" },
  quality_score: 4.5,
  quality_rating_count: 2,
};

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;
const fetchMock = vi.fn<Handler>();

function pipeline(overrides: Record<string, () => Response> = {}) {
  fetchMock.mockImplementation(async (url, init) => {
    const method = init?.method ?? "GET";
    const key = `${method} ${url}`;
    if (overrides[key]) return overrides[key]();
    if (key === "GET /api/proxy/graph/concepts/ledger") return Response.json(ledger);
    if (key === "GET /api/proxy/entities/handbook") return Response.json(handbook);
    if (key === "GET /api/proxy/entities/memo") return Response.json({ detail: "entity not found" }, { status: 404 });
    return Response.json({});
  });
}

const sent = (method: string) =>
  fetchMock.mock.calls.filter(([, init]) => (init?.method ?? "GET") === method).map(([url, init]) => ({ url, body: init?.body }));

beforeEach(() => {
  panel.conceptId = "ledger";
  panel.canGoBack = false;
  for (const fn of [router.refresh, router.push, toast.success, toast.error, panel.swap, panel.close, panel.back]) fn.mockReset();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe("ConceptPanel kind", () => {
  const kind = (kind_id: string, name: string, parent_kind_id: string | null = null) => ({
    kind_id, tenant: "t", name, aliases: [], parent_kind_id, origin: "induced" as const, state: "confirmed" as const, created_at: T, updated_at: T,
  });
  const kinds = [kind("product", "Product"), kind("rail", "Payment rail", "product")];

  it("shows the kind and its trail where kinds are supplied", async () => {
    pipeline({ "GET /api/proxy/graph/concepts/ledger": () => Response.json({ ...ledger, kind_id: "rail" }) });
    render(<ConceptPanel canWrite kinds={kinds} />);
    expect(await screen.findByText("Product › Payment rail")).toBeInTheDocument();
  });

  it("says No kind for an unkinded concept, and shows no Kind row without kinds", async () => {
    pipeline();
    const { unmount } = render(<ConceptPanel canWrite kinds={kinds} />);
    expect(await screen.findByText("No kind")).toBeInTheDocument();
    unmount();
    render(<ConceptPanel canWrite />);
    await screen.findByRole("dialog", { name: "Ledger" });
    expect(screen.queryByText("Kind")).toBeNull();
  });
});

describe("ConceptPanel states", () => {
  it("shows a skeleton until the concept arrives", async () => {
    pipeline();
    render(<ConceptPanel canWrite />);
    expect(screen.getByRole("dialog", { name: "Loading concept" })).toBeInTheDocument();
    expect(await screen.findByRole("dialog", { name: "Ledger" })).toBeInTheDocument();
  });

  it("names nothing for a missing or hidden concept", async () => {
    pipeline({ "GET /api/proxy/graph/concepts/ledger": () => Response.json({ detail: "concept not found" }, { status: 404 }) });
    render(<ConceptPanel canWrite />);
    expect(await screen.findByRole("dialog", { name: "Concept not available" })).toBeInTheDocument();
    expect(screen.queryByText("Ledger")).toBeNull();
    expect(screen.queryByRole("button", { name: "Promote" })).toBeNull();
  });

  it("offers Retry on a policy outage", async () => {
    let calls = 0;
    pipeline({
      "GET /api/proxy/graph/concepts/ledger": () =>
        ++calls === 1
          ? Response.json({ detail: { code: "policy_unavailable" } }, { status: 503 })
          : Response.json(ledger),
    });
    render(<ConceptPanel canWrite />);
    expect(await screen.findByRole("dialog", { name: "The access policy is unavailable" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("dialog", { name: "Ledger" })).toBeInTheDocument();
  });

  it("offers Retry on any other failure", async () => {
    pipeline({ "GET /api/proxy/graph/concepts/ledger": () => new Response("boom", { status: 500 }) });
    render(<ConceptPanel canWrite />);
    expect(await screen.findByRole("dialog", { name: "Couldn't load this concept" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

describe("ConceptPanel content", () => {
  it("shows the description, facts, source documents and relationships as sentences", async () => {
    pipeline();
    render(<ConceptPanel canWrite />);
    const dialog = await screen.findByRole("dialog", { name: "Ledger" });
    expect(within(dialog).getByText("The book of accounts.")).toBeInTheDocument();
    expect(within(dialog).getByText("GL")).toBeInTheDocument();
    expect(within(dialog).getByText("0 in · 1 out")).toBeInTheDocument();
    const sources = within(dialog).getByRole("region", { name: "Source documents" });
    expect(await within(sources).findByRole("link", { name: "Handbook" })).toHaveAttribute("href", "/entities/handbook");
    expect(within(sources).getByText("How the books are kept.")).toBeInTheDocument();
    expect(within(sources).getByText("A guide to bookkeeping.")).toBeInTheDocument();
    // The memo answered 404: a document the viewer can't read isn't shown.
    expect(within(sources).queryByText("Memo")).toBeNull();
    const sentence = within(dialog).getByRole("button", { name: "General ledger" }).closest("p");
    expect(sentence).toHaveTextContent("Ledger uses General ledger");
  });

  it("walks to a related concept inside the panel", async () => {
    pipeline();
    render(<ConceptPanel canWrite />);
    fireEvent.click(await screen.findByRole("button", { name: "General ledger" }));
    expect(panel.swap).toHaveBeenCalledWith("gl");
  });

  it("shows Back only with panel history", async () => {
    pipeline();
    panel.canGoBack = true;
    render(<ConceptPanel canWrite />);
    fireEvent.click(await screen.findByRole("button", { name: "Back to the previous concept" }));
    expect(panel.back).toHaveBeenCalled();
  });
});

describe("ConceptPanel actions", () => {
  it("promotes through the write helper and refreshes", async () => {
    pipeline();
    render(<ConceptPanel canWrite />);
    fireEvent.click(await screen.findByRole("button", { name: "Promote" }));
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
    expect(sent("POST")).toEqual([{ url: "/api/proxy/graph/concepts/ledger/promote", body: '{"reason":"admin review"}' }]);
    expect(toast.success).toHaveBeenCalledWith("Concept promoted");
  });

  it("tombstones only after confirming, then closes the panel", async () => {
    pipeline();
    render(<ConceptPanel canWrite />);
    fireEvent.click(await screen.findByRole("button", { name: "Tombstone" }));
    expect(sent("DELETE")).toEqual([]);
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Tombstone" }));
    await waitFor(() => expect(panel.close).toHaveBeenCalled());
    expect(sent("DELETE")).toEqual([{ url: "/api/proxy/graph/concepts/ledger", body: '{"reason":"admin review"}' }]);
    expect(router.refresh).toHaveBeenCalled();
  });

  it("edits name, description and aliases in the panel", async () => {
    pipeline();
    render(<ConceptPanel canWrite />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "Main ledger" } });
    fireEvent.change(screen.getByRole("textbox", { name: /Aliases/ }), { target: { value: "GL, books" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent("PATCH")).toHaveLength(1));
    expect(JSON.parse(String(sent("PATCH")[0].body))).toEqual({
      name: "Main ledger",
      description: "The book of accounts.",
      aliases: ["GL", "books"],
      reason: "admin edit",
    });
  });

  it("opens the concept in the map from another tab", async () => {
    pipeline();
    const onOpenInMap = vi.fn();
    render(<ConceptPanel canWrite onOpenInMap={onOpenInMap} />);
    const more = await screen.findByRole("button", { name: "More actions" });
    // Radix menus answer to the keyboard; jsdom has no PointerEvent.
    fireEvent.keyDown(more, { key: "Enter" });
    const item = await screen.findByRole("menuitem", { name: "Open in map" });
    item.focus();
    fireEvent.keyDown(item, { key: "Enter" });
    expect(onOpenInMap).toHaveBeenCalledWith("ledger");
  });

  it("offers Open full page, to the ontology's concept page", async () => {
    pipeline();
    render(<ConceptPanel canWrite onOpenInMap={() => {}} />);
    fireEvent.keyDown(await screen.findByRole("button", { name: "More actions" }), { key: "Enter" });
    await screen.findByRole("menuitem", { name: "Merge into…" });
    expect(screen.getByRole("menuitem", { name: "Open full page" })).toHaveAttribute("href", "/ontology/concepts/ledger");
  });

  it("gives a reader no writes and no description editing", async () => {
    pipeline();
    render(<ConceptPanel canWrite={false} onOpenInMap={() => {}} />);
    await screen.findByRole("dialog", { name: "Ledger" });
    for (const name of ["Promote", "Demote", "Edit", "Tombstone"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    fireEvent.keyDown(screen.getByRole("button", { name: "More actions" }), { key: "Enter" });
    expect(await screen.findByRole("menuitem", { name: "Open in map" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Open full page" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Merge into…" })).toBeNull();
  });
});

describe("ConceptPanel community", () => {
  const community = { id: "k1", label: "Section parsing", size: 12 };

  it("shows the community with its summary and shows it on the map", async () => {
    pipeline({
      "GET /api/proxy/graph/concepts/ledger": () => Response.json({ ...ledger, community }),
      "GET /api/proxy/graph/concepts/ledger/community": () =>
        Response.json({ community: { ...community, summary: "Parses sections.", nodes: [], edges: [] } }),
    });
    const onShowCommunity = vi.fn();
    render(<ConceptPanel canWrite onShowCommunity={onShowCommunity} />);
    const section = await screen.findByRole("region", { name: "Community" });
    expect(within(section).getByText("Section parsing")).toBeInTheDocument();
    expect(await within(section).findByText("Parses sections.")).toBeInTheDocument();
    fireEvent.click(within(section).getByRole("button", { name: "Show community" }));
    expect(onShowCommunity).toHaveBeenCalledWith("ledger");
  });

  it("says so when the concept is in no community, and omits the section without the field", async () => {
    pipeline({ "GET /api/proxy/graph/concepts/ledger": () => Response.json({ ...ledger, community: null }) });
    const { unmount } = render(<ConceptPanel canWrite />);
    expect(await screen.findByText("Not in a community yet.")).toBeInTheDocument();
    unmount();
    pipeline();
    render(<ConceptPanel canWrite />);
    await screen.findByText("The book of accounts.");
    expect(screen.queryByRole("region", { name: "Community" })).toBeNull();
  });
});
