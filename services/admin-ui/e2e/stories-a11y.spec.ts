// Axe (WCAG 2.2 A and AA) on every Storybook story, in both themes, against the
// static build. Run with `make storybook-a11y`; playwright.storybook.config.ts
// serves storybook-static. Fails on a serious or critical finding
// STORY_EXCEPTIONS doesn't list, and on a listed one that's gone.
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { STORY_EXCEPTIONS } from "./a11y-exceptions";
import { checkPage, describeFinding } from "./axe";
import { THEMES } from "./settle";

interface IndexEntry {
  id: string;
  title: string;
  name: string;
  type: "story" | "docs";
}

const here = path.dirname(fileURLToPath(import.meta.url));
const index = JSON.parse(readFileSync(path.join(here, "../storybook-static/index.json"), "utf8")) as {
  entries: Record<string, IndexEntry>;
};
const stories = Object.values(index.entries).filter((entry) => entry.type === "story");

test("the build has stories, and every story exception names one of them", () => {
  // An empty index (a broken stories glob) would otherwise pass vacuously.
  expect(stories.length).toBeGreaterThan(0);
  const ids = new Set(stories.map((story) => story.id));
  expect(STORY_EXCEPTIONS.filter((entry) => !ids.has(entry.story)).map((entry) => entry.story)).toEqual([]);
});

for (const story of stories) {
  test(`${story.title} / ${story.name}, light and dark`, async ({ page }) => {
    const entries = STORY_EXCEPTIONS.filter((entry) => entry.story === story.id);
    const failures: string[] = [];
    const used = new Set<(typeof entries)[number]>();
    for (const theme of THEMES) {
      await page.goto(`/iframe.html?id=${story.id}&viewMode=story&globals=theme:${theme}`);
      await expect(page.locator("#storybook-root > *").first()).toBeAttached();
      await page.waitForLoadState("networkidle");
      // The theme decorator toggles .dark in an effect, after the first render.
      await expect(page.locator("html")).toHaveClass(theme === "dark" ? /\bdark\b/ : /^(?!.*\bdark\b)/);
      const check = await checkPage(page, entries);
      for (const finding of check.unlisted) failures.push(describeFinding(`${story.id}, ${theme}`, finding));
      for (const entry of check.used) used.add(entry);
    }
    expect(failures, `serious or critical axe findings in ${story.id}`).toEqual([]);
    const stale = entries.filter((entry) => !used.has(entry));
    expect(
      stale.map((entry) => `${entry.rule} on ${entry.target}`),
      `listed in e2e/a11y-exceptions.ts for ${story.id} but no longer found: remove them`,
    ).toEqual([]);
  });
}
