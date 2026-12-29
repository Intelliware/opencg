// Quiet motion (design D10, task 6.4). Under reduced motion the tokens are 0ms
// and nothing animates, yet the palette, drawer and user menu still close with
// Esc. With motion allowed, each enter and exit lasts 200 ms or less, and the
// loading shimmer cycles no faster than once every 1.5 s.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./fixtures";
import { DESKTOP, PHONE } from "./routes";
import { waitForStill } from "./settle";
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
 * can start a frame after its element is visible, so this waits for that too.
 */
async function motions(page: Page): Promise<Motion[]> {
  await waitForStill(page);
  return page.evaluate(() => window.__motions.splice(0));
}

/** Animations running right now, by name. */
const running = (page: Page) =>
  page.evaluate(() =>
    document.getAnimations().map((animation) => {
      const name =
        "animationName" in animation
          ? animation.animationName
          : "transitionProperty" in animation
            ? animation.transitionProperty
            : animation.id;
      return `${animation.constructor.name} ${String(name)}`;
    }),
  );

/** A CSS time ("180ms", "0.18s", "0s") in milliseconds. */
function durationMs(value: string): number {
  const match = /^(-?[\d.]+)(ms|s)$/.exec(value);
  if (!match) throw new Error(`not a CSS time: "${value}"`);
  return parseFloat(match[1]) * (match[2] === "s" ? 1000 : 1);
}

/**
 * A real loading skeleton: the Entities page's loading state, held on screen
 * by delaying the navigation's own request. Prefetches pass, so the loading
 * state is ready when the link is clicked. Returns its first block's animation.
 */
async function skeletonAnimation(page: Page) {
  await page.goto("/help");
  await page.waitForLoadState("networkidle");
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    (url) => url.pathname === "/entities",
    async (route) => {
      if (!route.request().headers()["next-router-prefetch"]) await held;
      await route.continue().catch(() => {});
    },
  );
  await page.locator("aside").getByRole("link", { name: "Entities", exact: true }).click();
  // A skeleton block is an empty box inside the busy region, whatever its classes.
  const block = page.locator('main [aria-busy="true"] div:empty').first();
  await expect(block).toBeVisible();
  const style = await block.evaluate((element) => {
    const computed = getComputedStyle(element);
    return { name: computed.animationName, duration: computed.animationDuration };
  });
  release();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  return style;
}

test.describe("with reduced motion", () => {
  test.use({ reducedMotion: "reduce" });

  test("every motion token is 0ms", async ({ page }) => {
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
  });

  test("a loading skeleton doesn't animate", async ({ page }) => {
    expect((await skeletonAnimation(page)).name).toBe("none");
  });

  for (const surface of SURFACES) {
    test(`${surface.name} opens and closes with nothing animating`, async ({ page }) => {
      await page.setViewportSize(surface.viewport);
      await page.addInitScript(recordMotion);
      await page.goto("/");
      await page.waitForLoadState("networkidle");
      await motions(page);

      const opened = await surface.open(page);
      await expect(opened).toBeVisible();
      expect(await running(page), `animations running as ${surface.name} opens`).toEqual([]);
      expect(await motions(page), `motion while ${surface.name} opened`).toEqual([]);

      await page.keyboard.press("Escape");
      await expect(opened).toHaveCount(0);
      expect(await motions(page), `motion while ${surface.name} closed`).toEqual([]);
    });
  }

  test("the concept panel opens and closes with nothing animating", async ({ page, pipeline, run }) => {
    const { catalogue } = await pipeline.runConcepts(run.id);
    await page.addInitScript(recordMotion);
    await page.goto(`/graph?tab=concepts&search=${encodeURIComponent(run.id)}`);
    await page.waitForLoadState("networkidle");
    await motions(page);

    await page.locator(`main a[href$="concept=${catalogue.concept_id}"]`).click();
    const panel = page.getByRole("dialog", { name: catalogue.name });
    await expect(panel).toBeVisible();
    expect(await running(page), "animations running as the concept panel opens").toEqual([]);
    expect(await motions(page), "motion while the concept panel opened").toEqual([]);

    await page.keyboard.press("Escape");
    await expect(panel).toHaveCount(0);
    expect(await motions(page), "motion while the concept panel closed").toEqual([]);
  });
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
    const { name, duration } = await skeletonAnimation(page);
    expect(name).toBe("shimmer");
    expect(durationMs(duration)).toBeGreaterThanOrEqual(1500);
  });
});
