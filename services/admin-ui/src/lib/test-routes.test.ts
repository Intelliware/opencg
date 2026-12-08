import { describe, expect, it } from "vitest";

import { testRoutesEnabled } from "./test-routes";

describe("testRoutesEnabled", () => {
  it.each([["dev"], ["test"]])("is on with the flag in %s", (environment) => {
    expect(testRoutesEnabled({ OPENCG__ADMIN_UI__TEST_ROUTES: "1", OPENCG__ENVIRONMENT: environment })).toBe(true);
  });

  it.each([
    ["no flag", { OPENCG__ENVIRONMENT: "dev" }],
    ["a flag other than 1", { OPENCG__ADMIN_UI__TEST_ROUTES: "true", OPENCG__ENVIRONMENT: "dev" }],
    ["an unset environment, which means production", { OPENCG__ADMIN_UI__TEST_ROUTES: "1" }],
    ["staging", { OPENCG__ADMIN_UI__TEST_ROUTES: "1", OPENCG__ENVIRONMENT: "staging" }],
    ["production", { OPENCG__ADMIN_UI__TEST_ROUTES: "1", OPENCG__ENVIRONMENT: "production" }],
  ])("is off with %s", (_, env) => {
    expect(testRoutesEnabled(env)).toBe(false);
  });
});
