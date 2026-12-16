import { describe, expect, it } from "vitest";

import { runLimited } from "./run-limited";

describe("runLimited", () => {
  it("keeps at most `limit` tasks in flight and the results in order", async () => {
    let inFlight = 0;
    let most = 0;
    const results = await runLimited([1, 2, 3, 4, 5, 6, 7, 8, 9], 4, async (n) => {
      inFlight++;
      most = Math.max(most, inFlight);
      await new Promise((resolve) => setTimeout(resolve, 10 - n));
      inFlight--;
      return n * 2;
    });
    expect(most).toBe(4);
    expect(results).toEqual([2, 4, 6, 8, 10, 12, 14, 16, 18]);
  });

  it("does nothing for no items", async () => {
    expect(await runLimited([], 4, async () => 1)).toEqual([]);
  });
});
