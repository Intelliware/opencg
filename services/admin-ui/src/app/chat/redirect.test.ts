import { describe, expect, it } from "vitest";

// @ts-expect-error -- the config is plain JavaScript with no declarations
import nextConfig from "../../../next.config.mjs";

describe("the /sandbox redirect", () => {
  it("is permanent and goes to /chat", async () => {
    const rules = await nextConfig.redirects();
    expect(rules).toContainEqual({ source: "/sandbox", destination: "/chat", permanent: true });
  });
});
