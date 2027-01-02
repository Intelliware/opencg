import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/components/ConceptPanel", () => ({ ConceptPanel: () => null }));
vi.mock("@/lib/concept-panel", () => ({ useConceptPanel: () => ({ detachHistory: vi.fn() }) }));

const { GraphConceptPanel } = await import("./GraphConceptPanel");

afterEach(() => window.history.replaceState(null, "", "/"));

describe("GraphConceptPanel's old detail links", () => {
  it.each([
    ["/graph?concept_id=c1", "?tab=concepts&concept=c1"],
    ["/graph?tab=concepts&concept_id=c1", "?tab=concepts&concept=c1"],
    ["/graph?tab=concepts&search=led&concept_id=c1", "?tab=concepts&search=led&concept=c1"],
  ])("rewrites %s to the panel's URL", (from, to) => {
    window.history.replaceState(null, "", from);
    const before = window.history.length;
    render(<GraphConceptPanel tab="concepts" canWrite onShowCommunity={() => {}} />);
    expect(window.location.pathname).toBe("/graph");
    expect(window.location.search).toBe(to);
    expect(window.history.length).toBe(before);
  });

  it("leaves a current URL alone", () => {
    window.history.replaceState(null, "", "/graph?tab=concepts&concept=c1");
    render(<GraphConceptPanel tab="concepts" canWrite onShowCommunity={() => {}} />);
    expect(window.location.search).toBe("?tab=concepts&concept=c1");
  });
});
