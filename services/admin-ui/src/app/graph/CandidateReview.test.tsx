import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AML_MANUAL, CANDIDATES, FACETS, KYC_PROCEDURES, VOCABULARY, candidate, evidence } from "@/components/fixtures-candidates";
import { sendCandidateCommand } from "@/lib/shortcuts";

const { router, write, toast, panel } = vi.hoisted(() => ({
  router: { push: vi.fn(), replace: vi.fn(), refresh: vi.fn() },
  write: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
  panel: { open: vi.fn() },
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin-write", () => ({ adminWrite: write }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/lib/concept-panel", () => ({ useConceptPanel: () => panel }));

const { CandidateReview } = await import("./CandidateReview");

type Props = Partial<React.ComponentProps<typeof CandidateReview>>;

function renderReview(props: Props = {}) {
  return render(
    <CandidateReview
      items={CANDIDATES}
      facets={FACETS}
      page={1}
      hasMore={false}
      filters={{ sort: "document" }}
      vocabulary={VOCABULARY}
      canWrite
      {...props}
    />,
  );
}

const ok = { ok: true, body: null };

beforeEach(() => {
  for (const fn of [router.push, router.replace, router.refresh, write, toast.success, toast.error, panel.open]) fn.mockReset();
  write.mockResolvedValue(ok);
});

describe("CandidateReview grouping", () => {
  it("groups by first document with the whole group's count", () => {
    renderReview();
    const groups = screen.getAllByRole("region");
    expect(groups.map((g) => within(g).getByRole("heading").textContent)).toEqual(["AML Programme Manual", "KYC procedures"]);
    expect(within(groups[0]).getByText("2 candidates")).toBeInTheDocument();
    expect(within(groups[1]).getByText("1 candidate")).toBeInTheDocument();
    // e3 cites the runbook and KYC procedures, and sits under the first by title.
    expect(within(groups[0]).queryByRole("article", { name: /Beneficial Ownership/ })).not.toBeInTheDocument();
    expect(within(groups[1]).getByRole("article", { name: /Beneficial Ownership/ })).toBeInTheDocument();
  });

  it("marks a group that started on an earlier page as continued", () => {
    const facets = {
      ...FACETS,
      documents: [
        { value: "d-aml", title: "AML Programme Manual", count: 60, grouped: 60 },
        { value: "d-kyc", title: "KYC procedures", count: 1, grouped: 1 },
      ],
    };
    renderReview({ facets, page: 2, hasMore: false });
    expect(screen.getByRole("heading", { name: "AML Programme Manual (continued)" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "KYC procedures" })).toBeInTheDocument();
    expect(screen.getByText("60 candidates")).toBeInTheDocument();
  });

  it("lists other sorts flat", () => {
    renderReview({ filters: { sort: "confidence" } });
    expect(screen.queryByRole("region")).not.toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(3);
  });
});

describe("CandidateReview filters in the URL", () => {
  it("puts a type in the URL and keeps the sort", () => {
    renderReview({ filters: { sort: "newest" } });
    fireEvent.change(screen.getByLabelText("Relationship type"), { target: { value: "depends_on" } });
    expect(router.push).toHaveBeenCalledWith("/graph?tab=candidates&type=depends_on&sort=newest");
  });

  it("drops the page and the default sort", () => {
    renderReview({ filters: { sort: "confidence", type: "part_of" }, page: 3 });
    fireEvent.change(screen.getByLabelText("Sort by"), { target: { value: "document" } });
    expect(router.push).toHaveBeenCalledWith("/graph?tab=candidates&type=part_of");
    fireEvent.change(screen.getByLabelText("Source document"), { target: { value: "d-kyc" } });
    expect(router.push).toHaveBeenLastCalledWith("/graph?tab=candidates&type=part_of&document=d-kyc&sort=confidence");
  });

  it("lists each filter's values with counts", () => {
    renderReview();
    expect(within(screen.getByLabelText("Relationship type")).getByRole("option", { name: "depends_on · 2" })).toBeInTheDocument();
    expect(within(screen.getByLabelText("Source document")).getByRole("option", { name: "AML Programme Manual · 2" })).toBeInTheDocument();
  });
});

describe("CandidateReview confidence", () => {
  it("hides identical confidence and says so once", () => {
    renderReview({ facets: { ...FACETS, confidence_min: 1, confidence_max: 1 } });
    expect(screen.getByText("Every candidate here has confidence 1.00, so it isn’t shown. Judge them by their evidence.")).toBeInTheDocument();
    expect(screen.queryByTitle("Confidence")).not.toBeInTheDocument();
  });

  it("shows varying confidence on every row", () => {
    renderReview();
    expect(screen.getAllByTitle("Confidence")).toHaveLength(3);
    expect(screen.queryByText(/Every candidate here has confidence/)).not.toBeInTheDocument();
  });
});

describe("CandidateReview single actions", () => {
  it("promotes one candidate and takes it off the list", async () => {
    renderReview();
    const row = screen.getByRole("article", { name: /Customer Risk Rating/ });
    fireEvent.click(within(row).getByRole("button", { name: "Promote" }));
    await waitFor(() => expect(screen.queryByRole("article", { name: /Customer Risk Rating/ })).not.toBeInTheDocument());
    expect(write).toHaveBeenCalledWith("/api/proxy/graph/edges/e2/promote", expect.objectContaining({ method: "POST" }), expect.objectContaining({ success: "Relationship promoted" }));
    expect(router.refresh).toHaveBeenCalled();
  });

  it("rejects one candidate as a tombstone with the review reason, after confirmation", async () => {
    renderReview();
    const row = screen.getByRole("article", { name: /Customer Risk Rating/ });
    fireEvent.click(within(row).getByRole("button", { name: "Reject" }));
    const dialog = screen.getByRole("alertdialog", { name: "Reject this candidate?" });
    expect(dialog).toHaveAccessibleDescription(/“Customer Risk Rating is part of KYC Programme”/);
    expect(write).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(write).toHaveBeenCalled());
    const [url, init] = write.mock.calls[0];
    expect(url).toBe("/api/proxy/graph/edges/e2");
    expect(init.method).toBe("DELETE");
    expect(JSON.parse(init.body)).toEqual({ reason: "rejected in candidate review" });
    await waitFor(() => expect(screen.queryByRole("article", { name: /Customer Risk Rating/ })).not.toBeInTheDocument());
  });

  it("opens the concept panel from a name in the sentence", () => {
    renderReview();
    const name = screen.getAllByRole("button", { name: "AML/ATF Policy" })[0];
    fireEvent.click(name);
    expect(panel.open).toHaveBeenCalledWith("e1-to", name);
  });
});

describe("CandidateReview bulk review", () => {
  const many = Array.from({ length: 13 }, (_, i) =>
    candidate(`b${i}`, { from_concept_name: `Concept ${i}`, evidence: [evidence(i, AML_MANUAL)] }),
  );
  const manyFacets = { ...FACETS, documents: [{ value: "d-aml", title: "AML Programme Manual", count: 13, grouped: 13 }] };

  it("promotes the selection four at a time and summarises a failure", async () => {
    let inFlight = 0;
    let most = 0;
    write.mockImplementation(async (url: string) => {
      inFlight++;
      most = Math.max(most, inFlight);
      await new Promise((resolve) => setTimeout(resolve, 5));
      inFlight--;
      return url.includes("/b7/") ? { ok: false, kind: "error", status: 409, message: "Edge changed under you." } : ok;
    });
    renderReview({ items: many, facets: manyFacets });
    fireEvent.click(screen.getByRole("checkbox", { name: "Select all candidates from AML Programme Manual" }));
    expect(screen.getByRole("toolbar", { name: "Selected candidates" })).toHaveTextContent("13 selected");
    fireEvent.click(screen.getByRole("button", { name: "Promote selected" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("12 promoted, 1 failed"));
    expect(most).toBe(4);
    expect(write.mock.calls.every(([, , opts]) => opts.toastErrors === false && opts.success === undefined)).toBe(true);
    expect(screen.getAllByRole("article")).toHaveLength(1);
    const failed = screen.getByRole("article", { name: /Concept 7/ });
    expect(failed).toHaveAccessibleDescription("Edge changed under you.");
    expect(within(failed).getByRole("checkbox")).toBeChecked();
    expect(screen.getByRole("toolbar")).toHaveTextContent("1 selected");
  });

  it("asks once before rejecting the selection, naming the count", async () => {
    renderReview({ items: many.slice(0, 8), facets: manyFacets });
    fireEvent.click(screen.getByRole("checkbox", { name: "Select all candidates from AML Programme Manual" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject selected" }));
    const dialog = screen.getByRole("alertdialog", { name: "Reject 8 candidates?" });
    expect(dialog).toHaveAccessibleDescription(/and 5 more leave the queue/);
    expect(write).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject 8" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("8 rejected"));
    expect(write).toHaveBeenCalledTimes(8);
  });

  it("selects a range with Shift-click", () => {
    renderReview({ items: many.slice(0, 5), facets: manyFacets });
    fireEvent.click(screen.getByRole("checkbox", { name: /^Select: Concept 1 / }));
    fireEvent.click(screen.getByRole("checkbox", { name: /^Select: Concept 3 / }), { shiftKey: true });
    expect(screen.getByRole("toolbar")).toHaveTextContent("3 selected");
  });
});

describe("CandidateReview by keyboard", () => {
  it("moves with J, promotes with P and lands on the next row", async () => {
    renderReview({ filters: { sort: "confidence" } });
    act(() => {
      sendCandidateCommand("next");
    });
    expect(screen.getAllByRole("article")[0]).toHaveFocus();
    act(() => {
      sendCandidateCommand("next");
    });
    const second = screen.getAllByRole("article")[1];
    expect(second).toHaveFocus();
    expect(second).toHaveAttribute("tabindex", "0");
    act(() => {
      sendCandidateCommand("promote");
    });
    await waitFor(() => expect(write).toHaveBeenCalledWith("/api/proxy/graph/edges/e2/promote", expect.anything(), expect.anything()));
    await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(2));
    await waitFor(() => expect(screen.getByRole("article", { name: /Beneficial Ownership/ })).toHaveFocus());
  });

  it("selects with X and confirms a reject from R", () => {
    renderReview({ filters: { sort: "confidence" } });
    act(() => {
      sendCandidateCommand("next");
      sendCandidateCommand("select");
    });
    expect(screen.getByRole("toolbar")).toHaveTextContent("1 selected");
    act(() => {
      sendCandidateCommand("reject");
    });
    expect(screen.getByRole("alertdialog", { name: "Reject this candidate?" })).toBeInTheDocument();
    expect(write).not.toHaveBeenCalled();
  });

  it("does nothing for a reader but move", () => {
    renderReview({ canWrite: false, filters: { sort: "confidence" } });
    act(() => {
      sendCandidateCommand("next");
      sendCandidateCommand("promote");
      sendCandidateCommand("select");
    });
    expect(write).not.toHaveBeenCalled();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Promote" })).not.toBeInTheDocument();
  });
});

describe("CandidateReview finished", () => {
  it("says there is nothing to review once the last candidate is resolved", async () => {
    renderReview({ items: [CANDIDATES[0]] });
    fireEvent.click(screen.getByRole("button", { name: "Promote" }));
    expect(await screen.findByRole("heading", { name: "Nothing to review" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the map" })).toHaveAttribute("href", "/graph?tab=map");
    expect(screen.queryByRole("link", { name: "Clear filters" })).not.toBeInTheDocument();
  });

  it("offers to clear filters when nothing matches them", () => {
    renderReview({ items: [], filters: { sort: "document", type: "part_of" } });
    expect(screen.getByRole("heading", { name: "Nothing to review" })).toBeInTheDocument();
    for (const link of screen.getAllByRole("link", { name: "Clear filters" })) expect(link).toHaveAttribute("href", "/graph?tab=candidates");
  });

  it("goes back a page when a later page is cleared", async () => {
    renderReview({ items: [candidate("e9", { evidence: [evidence(1, KYC_PROCEDURES)] })], page: 3, filters: { sort: "type" } });
    fireEvent.click(screen.getByRole("button", { name: "Promote" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/graph?tab=candidates&sort=type&page=2"));
  });
});
