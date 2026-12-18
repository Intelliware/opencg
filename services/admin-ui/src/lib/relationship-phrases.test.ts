import { describe, expect, it } from "vitest";
import { relationshipPhrase } from "./relationship-phrases";

describe("relationshipPhrase", () => {
  it("reads known types as verb phrases", () => {
    expect(relationshipPhrase("depends_on")).toBe("depends on");
    expect(relationshipPhrase("defined_in")).toBe("is defined in");
  });

  it("reads an unknown type as its words", () => {
    expect(relationshipPhrase("reports_to")).toBe("reports to");
    expect(relationshipPhrase("owns this programme")).toBe("owns this programme");
  });
});
