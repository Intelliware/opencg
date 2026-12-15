import type { Locator, Page } from "@playwright/test";

import { expect } from "./fixtures";

// The pipeline allows one Chat question or Agent run in flight per person, and the Chat and
// Agent specs run in parallel as the same personas, so a submit can meet the other's run.
const BUSY = /A run is already in progress|A question is already running/;

/**
 * Runs `attempt` (fill the form and submit) until the page shows `done`. When the other
 * spec's run makes it busy, waits, reloads to clear the form and the alert, and tries again.
 */
export async function submitWhenFree(
  page: Page,
  attempt: () => Promise<void>,
  done: Locator,
): Promise<void> {
  const busy = page.getByText(BUSY).first();
  for (let tries = 0; tries < 8; tries++) {
    await attempt();
    await expect(done.or(busy).first()).toBeVisible();
    if (await done.isVisible()) return;
    await page.waitForTimeout(2_000);
    await page.reload();
  }
  await expect(done).toBeVisible();
}
