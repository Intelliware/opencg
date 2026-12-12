import { afterEach, describe, expect, it, vi } from "vitest";

import { generateReference } from "./reference";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("generateReference", () => {
  it("is eight hex characters from randomUUID where the browser has it", () => {
    vi.spyOn(crypto, "randomUUID").mockReturnValue("abcdef12-0000-4000-8000-000000000000");
    expect(generateReference()).toBe("abcdef12");
  });

  it("still works over plain HTTP, where randomUUID does not exist", () => {
    const original = crypto.randomUUID;
    Object.defineProperty(crypto, "randomUUID", { configurable: true, value: undefined });
    try {
      const reference = generateReference();
      expect(reference).toMatch(/^[0-9a-f]{8}$/);
      expect(generateReference()).not.toBe(reference);
    } finally {
      Object.defineProperty(crypto, "randomUUID", { configurable: true, value: original });
    }
  });
});
