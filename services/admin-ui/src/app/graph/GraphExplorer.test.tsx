import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

// The canvas library touches window on import; the detail column is what is under test.
vi.mock("react-force-graph-2d", () => ({ default: () => null }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));

import { GraphExplorer } from "./GraphExplorer";

const concept = {
  concept_id: "c1",
  tenant: "acme",
  name: "Catalogue",
  state: "confirmed",
  confidence: 0.9,
  aliases: [],
  updated_at: "2026-12-01T00:00:00Z",
};

/** The traverse succeeds; the detail card's request answers with `detailStatus`. */
function stubPipeline(detailStatus: number) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.startsWith("/api/proxy/graph/traverse")) return Response.json({ nodes: [concept], edges: [] });
      if (detailStatus >= 400) return new Response("{}", { status: detailStatus });
      return Response.json({ ...concept, dedupe_key: "catalogue", created_at: concept.updated_at, neighbours_confirmed: [], neighbours_candidate: [] });
    }),
  );
}

const show = () =>
  render(<GraphExplorer initialFocus="c1" initialDepth={2} initialCandidates={false} />);

const placeholder = () => document.querySelector("aside[aria-hidden]");

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("GraphExplorer's detail column", () => {
  it("is held from the first render when the URL has a focus", () => {
    stubPipeline(200);
    show();
    expect(placeholder()).not.toBeNull();
  });

  it("is replaced by the card once it arrives", async () => {
    stubPipeline(200);
    show();
    await waitFor(() => expect(screen.getByText("Catalogue")).toBeInTheDocument());
    expect(placeholder()).toBeNull();
  });

  it.each([
    ["missing", 404],
    ["forbidden", 403],
  ])("stops waiting when the concept is %s, rather than shimmering forever", async (_, status) => {
    stubPipeline(status);
    show();
    await waitFor(() => expect(placeholder()).toBeNull());
  });

  it("stops waiting when the request fails outright", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.startsWith("/api/proxy/graph/traverse")) return Response.json({ nodes: [concept], edges: [] });
        throw new TypeError("Failed to fetch");
      }),
    );
    show();
    await waitFor(() => expect(placeholder()).toBeNull());
  });
});
