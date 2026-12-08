// Quiet motion (design D10, task 6.4). Under reduced motion the tokens are 0ms
// and nothing animates, yet the palette, drawer and user menu still close with
// Esc. With motion allowed, each enter and exit lasts 200 ms or less, and the
// loading shimmer cycles no faster than once every 1.5 s.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { DESKTOP, PHONE } from "./routes";
import { openUserMenu } from "./shell";

interface Surface {
  name: string;
  viewport: typeof DESKTOP;
  open: (page: Page) => Promise<Locator>;
}

const SURFACES: Surface[] = [
  {
    name: "the palette",
    viewport: DESKTOP,
    open: async (page) => {
      await page.keyboard.press("ControlOrMeta+k");
      return page.getByRole("dialog", { name: "Command palette" });
    },
  },
  { name: "the user menu", viewport: DESKTOP, open: (page) => openUserMenu(page) },
  {
    name: "the phone drawer",
    viewport: PHONE,
    open: async (page) => {
      await page.getByRole("button", { name: "Open navigation" }).click();
      return page.getByRole("dialog", { name: "Navigation" });
    },
  },
];

interface Motion {
  kind: string;
  name: string;
  /** Delay plus active duration, in ms; Infinity for an endless animation. */
  ms: number;
}

declare global {
  interface Window {
    __motions: Motion[];
  }
}

/** Records every CSS animation and transition as it starts, so none is missed by sampling late. */
function recordMotion() {
  window.__motions = [];
  const record = (event: Event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    for (const animation of target.getAnimations()) {
      const timing = animation.effect?.getComputedTiming();
      if (!timing) continue;
      const active = Number(timing.activeDuration);
      window.__motions.push({
        kind: animation.constructor.name,
        name:
          "animationName" in animation
            ? String(animation.animationName)
            : "transitionProperty" in animation
              ? String(animation.transitionProperty)
              : "",
        ms: (Number(timing.delay) || 0) + (Number.isFinite(active) ? active : Infinity),
      });
    }
  };
  document.addEventListener("animationstart", record, true);
  document.addEventListener("transitionrun", record, true);
}

/**
 * What started since the last call, once it has finished. An enter animation
 * can start a frame after its element is visible, so wait two frames first.
 */
async function motions(page: Page): Promise<Motion[]> {
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await page.waitForFunction(() =>
    document
      .getAnimations()
      .every((animation) => animation.playState !== "running" || animation.effect?.getComputedTiming().iterations === Infinity),
  );
  return page.evaluate(() => window.__motions.splice(0));
}

/** A CSS time ("180ms", "0.18s", "0s") in milliseconds. */
function durationMs(value: string): number {
  const match = /^(-?[\d.]+)(ms|s)$/.exec(value);
  if (!match) throw new Error(`not a CSS time: "${value}"`);
  return parseFloat(match[1]) * (match[2] === "s" ? 1000 : 1);
}

/** The shimmer, read from the real stylesheet on a skeleton-classed element. */
async function shimmer(page: Page) {
  return page.evaluate(() => {
    const probe = document.createElement("div");
    probe.className = "animate-shimmer";
    document.body.append(probe);
    const style = getComputedStyle(probe);
    const result = { name: style.animationName, seconds: parseFloat(style.animationDuration) };
    probe.remove();
    return result;
  });
}

test.describe("with reduced motion", () => {
  test.use({ reducedMotion: "reduce" });

  test("every motion token is 0ms and the skeleton doesn't animate", async ({ page }) => {
    await page.goto("/");
    const tokens = await page.evaluate(() => {
      const style = getComputedStyle(document.documentElement);
      return ["--duration-fast", "--duration-base"].map((name) => [name, style.getPropertyValue(name).trim()]);
    });
    // The production CSS minifier writes 0ms as 0s; both are zero.
    expect(tokens.map(([name, value]) => [name, durationMs(value)])).toEqual([
      ["--duration-fast", 0],
      ["--duration-base", 0],
    ]);
    expect((await shimmer(page)).name).toBe("none");
  });

  for (const surface of SURFACES) {
    test(`${surface.name} opens with nothing animating and closes with Esc`, async ({ page }) => {
      await page.setViewportSize(surface.viewport);
      await page.goto("/");
      await page.waitForLoadState("networkidle");
      const opened = await surface.open(page);
      await expect(opened).toBeVisible();
      const running = await page.evaluate(() =>
        document.getAnimations().map((animation) => `${animation.constructor.name} ${animation.id}`),
      );
      expect(running, `animations running while ${surface.name} is open`).toEqual([]);
      await page.keyboard.press("Escape");
      await expect(opened).toHaveCount(0);
    });
  }
});

test.describe("with motion allowed", () => {
  test.use({ reducedMotion: "no-preference" });

  for (const surface of SURFACES) {
    test(`${surface.name} enters and exits in 200 ms or less`, async ({ page }) => {
      await page.setViewportSize(surface.viewport);
      await page.addInitScript(recordMotion);
      await page.goto("/");
      await page.waitForLoadState("networkidle");
      await motions(page);

      const opened = await surface.open(page);
      await expect(opened).toBeVisible();
      const enter = await motions(page);
      expect(enter.length, `${surface.name} has an enter animation`).toBeGreaterThan(0);
      expect(enter.filter((motion) => motion.ms > 200), `${surface.name}'s enter motion over 200 ms`).toEqual([]);

      await page.keyboard.press("Escape");
      await expect(opened).toHaveCount(0);
      const exit = await motions(page);
      expect(exit.filter((motion) => motion.ms > 200), `${surface.name}'s exit motion over 200 ms`).toEqual([]);
    });
  }

  test("the loading shimmer cycles once every 1.5 s or slower", async ({ page }) => {
    await page.goto("/");
    const { name, seconds } = await shimmer(page);
    expect(name).toBe("shimmer");
    expect(seconds).toBeGreaterThanOrEqual(1.5);
  });
});
