import { defineConfig, devices } from "@playwright/test";

const CI = Boolean(process.env.CI);
const PORT = Number(process.env.STORYBOOK_A11Y_PORT ?? 6107);

// The Storybook accessibility gate (make storybook-a11y): no stack, no global
// setup, just the static build. The e2e suite's config ignores this spec.
export default defineConfig({
  testDir: "./e2e",
  testMatch: "stories-a11y.spec.ts",
  fullyParallel: true,
  forbidOnly: CI,
  workers: CI ? 2 : undefined,
  reporter: CI ? [["list"], ["github"]] : [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: `http://127.0.0.1:${PORT}`,
  },
  webServer: {
    command: `node scripts/serve-static.mjs storybook-static ${PORT}`,
    url: `http://127.0.0.1:${PORT}/index.json`,
    reuseExistingServer: !CI,
  },
});
