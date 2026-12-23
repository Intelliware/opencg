// The admin UI guide's screenshots (`make screenshots`): one signed-in capture
// pass against a running demo stack with the Juniper Bay corpus loaded. Not part
// of the e2e suite: playwright.config.ts's testDir only matches *.spec.ts files,
// and e2e/screenshots/capture.ts is named so that it never matches.
import { defineConfig, devices } from "@playwright/test";

import { ADMIN_URL } from "./e2e/env";

export default defineConfig({
  testDir: "./e2e/screenshots",
  testMatch: "capture.ts",
  globalSetup: "./e2e/screenshots/global-setup.ts",
  timeout: 120_000,
  expect: { timeout: 20_000 },
  workers: 1,
  retries: 0,
  fullyParallel: false,
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: ADMIN_URL,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "America/Toronto",
    locale: "en-CA",
    trace: "off",
    screenshot: "off",
  },
});
