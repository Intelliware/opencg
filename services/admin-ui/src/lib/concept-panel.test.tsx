import { act, render, waitFor } from "@testing-library/react";
import { useEffect } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

// Next keeps useSearchParams in step with the History API; read the live URL the same way.
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

import { ConceptPanelProvider, PANEL_HISTORY, useConceptPanel, type ConceptPanelApi } from "./concept-panel";

const latest: { current: ConceptPanelApi | null } = { current: null };
function Probe() {
  const value = useConceptPanel();
  useEffect(() => {
    latest.current = value;
  });
  return null;
}

function mount(url: string) {
  window.history.replaceState(null, "", url);
  return render(
    <ConceptPanelProvider>
      <Probe />
    </ConceptPanelProvider>,
  );
}

const search = () => window.location.search;

beforeEach(() => {
  window.history.replaceState(null, "", "/");
});

describe("concept panel URL state", () => {
  it("opens with a new history entry that keeps the page's own parameters", () => {
    mount("/graph?tab=candidates&type=uses");
    const before = window.history.length;
    act(() => latest.current!.open("c1"));
    expect(search()).toBe("?tab=candidates&type=uses&concept=c1");
    expect(window.history.length).toBe(before + 1);
    expect(latest.current!.conceptId).toBe("c1");
  });

  it("swaps in place and walks back through the panel's own history", () => {
    mount("/graph?tab=concepts");
    act(() => latest.current!.open("ledger"));
    const length = window.history.length;
    act(() => latest.current!.swap("general-ledger"));
    expect(search()).toBe("?tab=concepts&concept=general-ledger");
    expect(window.history.length).toBe(length);
    expect(latest.current!.canGoBack).toBe(true);
    act(() => latest.current!.back());
    expect(search()).toBe("?tab=concepts&concept=ledger");
    expect(latest.current!.canGoBack).toBe(false);
  });

  it("closes by stepping back over the entry it opened", async () => {
    mount("/graph?tab=candidates&type=uses");
    act(() => latest.current!.open("c1"));
    act(() => latest.current!.close());
    await waitFor(() => expect(search()).toBe("?tab=candidates&type=uses"));
  });

  it("closes a link opened with the panel open by removing the parameter", () => {
    mount("/graph?tab=concepts&concept=c1");
    const length = window.history.length;
    expect(latest.current!.conceptId).toBe("c1");
    act(() => latest.current!.close());
    expect(search()).toBe("?tab=concepts");
    expect(window.history.length).toBe(length);
  });

  it("remembers at most ten concepts", () => {
    mount("/graph?tab=map");
    act(() => latest.current!.open("c0"));
    for (let i = 1; i <= PANEL_HISTORY + 3; i++) act(() => latest.current!.swap(`c${i}`));
    let steps = 0;
    while (latest.current!.canGoBack) {
      act(() => latest.current!.back());
      steps++;
    }
    expect(steps).toBe(PANEL_HISTORY);
  });

  it("remembers what to return focus to", () => {
    mount("/graph");
    const button = document.createElement("button");
    act(() => latest.current!.open("c1", button));
    expect(latest.current!.opener()).toBe(button);
  });
});
