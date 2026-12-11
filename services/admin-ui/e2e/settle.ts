// Waiting for a page to be still, shared by the gates and the Storybook check.
// No stack fixtures here: the Storybook check runs without a stack.
import type { Page } from "@playwright/test";

export const THEMES = ["light", "dark"] as const;
export type Theme = (typeof THEMES)[number];

/**
 * Fonts loaded, two frames gone by, and every finite animation finished. An
 * enter animation can start a frame after its element is visible, and axe or
 * a motion check run mid-animation sees blended colours and scaled targets.
 */
export async function waitForStill(page: Page): Promise<void> {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  await page.waitForFunction(() =>
    document
      .getAnimations()
      .every((animation) => animation.playState !== "running" || animation.effect?.getComputedTiming().iterations === Infinity),
  );
}
