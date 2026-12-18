import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ConceptKind } from "@opencg/shared";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fixtureKind, fixtureKinds } from "@/components/ontology-kind-fixtures";

const nav = vi.hoisted(() => ({ refresh: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => nav }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), message: vi.fn() } }));

const { KindCandidateAliases, KindPageActions, KindReviewList } = await import("./KindActions");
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

const candidate: ConceptKind = fixtureKind("reg", "Regulatory control", null, "candidate", { candidate_aliases: [{ label_id: "l1", value: "Controls" }] });
const all = [...fixtureKinds.filter((k) => k.kind_id !== "reg"), candidate];

function list() {
  render(<KindReviewList kinds={[candidate]} allKinds={all} examples={[[]]} />);
}

describe("KindReviewList", () => {
  it("confirms a kind and refreshes", async () => {
    list();
    fireEvent.click(screen.getByRole("button", { name: "Confirm kind Regulatory control" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
    expect(calls()).toEqual([["POST", "kinds/reg/promote", { reason: "admin review" }]]);
  });

  it("rejects a kind only after the confirm dialog", async () => {
    list();
    fireEvent.click(screen.getByRole("button", { name: "Reject kind Regulatory control" }));
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "Reject kind" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
    expect(calls()).toEqual([["DELETE", "kinds/reg", { reason: "admin review" }]]);
  });

  it("renames, and shows the failure inside the dialog", async () => {
    list();
    fireEvent.keyDown(screen.getByRole("button", { name: "More actions for Regulatory control" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("menuitem", { name: "Rename…" }));
    fireEvent.change(await screen.findByLabelText("Kind name"), { target: { value: "Controls" } });
    fetchMock.mockResolvedValueOnce(json({ detail: "That name is taken." }, 409));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That name is taken.");
    expect(calls()[0]).toEqual(["PATCH", "kinds/reg", { name: "Controls", reason: "admin edit" }]);
    expect(nav.refresh).not.toHaveBeenCalled();
  });

  it("changes the parent, excluding the kind itself, and can clear it", async () => {
    list();
    fireEvent.keyDown(screen.getByRole("button", { name: "More actions for Regulatory control" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("menuitem", { name: "Change parent…" }));
    expect(screen.queryByRole("option", { name: /Regulatory control/ })).toBeNull();
    fireEvent.click(await screen.findByRole("option", { name: /^No parent/ }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
    expect(calls()).toEqual([["PATCH", "kinds/reg", { parent_kind_id: null, reason: "admin edit" }]]);
  });

  it("merges into the chosen kind and opens it", async () => {
    list();
    fireEvent.keyDown(screen.getByRole("button", { name: "More actions for Regulatory control" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("menuitem", { name: "Merge into…" }));
    fireEvent.click(await screen.findByRole("option", { name: "Product" }));
    fireEvent.click(screen.getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ontology/kinds/product"));
    expect(calls()).toEqual([["POST", "kinds/merge", { into_id: "product", from_ids: ["reg"], reason: "admin merge" }]]);
  });

  it("promotes and rejects a candidate alias through the alias routes", async () => {
    list();
    fireEvent.click(screen.getByRole("button", { name: "Promote alias Controls" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: "Reject alias Controls" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalledTimes(2));
    expect(calls()).toEqual([
      ["POST", "kinds/reg/aliases/l1/promote", { reason: "admin review" }],
      ["DELETE", "kinds/reg/aliases/l1", { reason: "admin review" }],
    ]);
  });

  it("refreshes after a 404 so the page says the kind is gone", async () => {
    fetchMock.mockResolvedValueOnce(json({ detail: "nope" }, 404));
    list();
    fireEvent.click(screen.getByRole("button", { name: "Confirm kind Regulatory control" }));
    await waitFor(() => expect(nav.refresh).toHaveBeenCalled());
  });
});

describe("KindPageActions", () => {
  it("shows Confirm and Reject only for a candidate, and registers the palette actions", async () => {
    const view = render(<KindPageActions kind={candidate} kinds={all} />);
    expect(screen.getByRole("button", { name: "Confirm" })).toBeInTheDocument();
    expect(runPageAction("kind-confirm")).toBe(true);
    await waitFor(() => expect(calls()).toEqual([["POST", "kinds/reg/promote", { reason: "admin review" }]]));
    view.unmount();
    render(<KindPageActions kind={fixtureKind("rail", "Payment rail", "product")} kinds={all} />);
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    expect(runPageAction("kind-confirm")).toBe(false);
  });

  it("opens the rename, parent and merge dialogs from the palette actions", async () => {
    render(<KindPageActions kind={candidate} kinds={all} />);
    runPageAction("kind-rename");
    expect(await screen.findByLabelText("Kind name")).toBeInTheDocument();
  });

  it("goes to the review list after a reject", async () => {
    render(<KindPageActions kind={candidate} kinds={all} />);
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.click(await screen.findByRole("button", { name: "Reject kind" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ontology/kinds"));
  });
});

describe("KindCandidateAliases", () => {
  it("lists the aliases with a disclosure each that reads that label's lineage", async () => {
    fetchMock.mockImplementation(async (url) => (String(url).includes("/lineage/") ? json({ items: [], total: 0 }) : json({})));
    render(<KindCandidateAliases kind={candidate} aliases={candidate.candidate_aliases ?? []} />);
    fireEvent.click(screen.getByRole("button", { name: "Where the alias Controls came from" }));
    await screen.findByText("No lineage to show");
    expect(calls()).toEqual([[undefined, "lineage/kind_label/l1", undefined]]);
  });

  it("says there is nothing to show with no aliases", () => {
    render(<KindCandidateAliases kind={candidate} aliases={[]} />);
    expect(screen.getByText("No candidate aliases to show")).toBeInTheDocument();
  });
});
