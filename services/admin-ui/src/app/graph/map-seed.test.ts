import { describe, expect, it } from "vitest";

import { busiestConcept } from "./map-seed";

const edge = (from: string, to: string) => ({ from_concept_id: from, to_concept_id: to });

describe("busiestConcept", () => {
  it("picks the concept at the end of the most edges", () => {
    expect(busiestConcept([edge("a", "b"), edge("c", "b"), edge("c", "d")])).toBe("b");
  });

  it("gives a tie to the concept seen first", () => {
    expect(busiestConcept([edge("a", "b"), edge("c", "d")])).toBe("a");
  });

  it("has nothing to pick without edges", () => {
    expect(busiestConcept([])).toBeNull();
  });
});
