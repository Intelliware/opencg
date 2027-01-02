import type { Page, Request } from "@playwright/test";

import { GO_TARGETS } from "../src/lib/nav";
import { SHORTCUTS } from "../src/lib/shortcuts";
import { ADMIN_URL, OIDC_ISSUER, TEST_AUTH_MODE, USERS } from "./env";
import { expect, test, watchPage } from "./fixtures";
import { signInThroughIdp } from "./idp";

const palette = (page: Page) => page.getByRole("dialog", { name: "Command palette" });
const paletteInput = (page: Page) => palette(page).getByRole("combobox");
const activeOption = (page: Page) => palette(page).locator('[role="option"][aria-selected="true"]');
const sidebarSearch = (page: Page) => page.locator("aside").getByRole("button", { name: "Search or jump to…" });

async function openPalette(page: Page) {
  await page.keyboard.press("ControlOrMeta+k");
  await expect(paletteInput(page)).toBeFocused();
}

/** Vector searches the browser sends itself; a hand-off should send none. */
function watchClientSearches(page: Page): string[] {
  const urls: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/proxy/search/vector")) urls.push(request.url());
  });
  return urls;
}

/** The vector search's query token count, which tells two searches' results apart. */
const queryTokens = (page: Page) =>
  page
    .getByTestId("search-usage")
    .locator("dl > div")
    .filter({ has: page.locator("dt", { hasText: /^Query tokens$/ }) })
    .locator("dd");

/** Opens the palette, types, and runs the active result. */
async function runFromPalette(page: Page, text: string) {
  await openPalette(page);
  await paletteInput(page).fill(text);
  await page.keyboard.press("Enter");
  await expect(palette(page)).toHaveCount(0);
}

test.describe("the command palette", () => {
  test("opens, filters and runs from the keyboard", async ({ page }) => {
    await page.goto("/queries");
    await openPalette(page);
    await paletteInput(page).fill("ent");
    await expect(activeOption(page)).toHaveText(/Go to Entities/);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(`${ADMIN_URL}/entities`);
  });

  test("Esc closes it and returns focus to the control that opened it", async ({ page }) => {
    await page.goto("/");
    await sidebarSearch(page).click();
    await expect(paletteInput(page)).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(palette(page)).toHaveCount(0);
    await expect(sidebarSearch(page)).toBeFocused();
  });

  test("opens from inside a text field", async ({ page }) => {
    await page.goto("/vectors");
    await page.getByPlaceholder("Search the catalogue…").focus();
    await openPalette(page);
  });

  test("makes no request of any kind to open and filter", async ({ page }) => {
    await page.goto("/");
    // Let the page's own prefetches finish before counting.
    await page.waitForLoadState("networkidle");
    const requests: Request[] = [];
    page.on("request", (request) => requests.push(request));

    await openPalette(page);
    await paletteInput(page).fill("ent");
    await paletteInput(page).fill("fee schedule");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowUp");

    expect(requests.map((r) => `${r.resourceType()} ${r.url()}`)).toEqual([]);
  });

  test("leaves focus where a command put it, not on the opener", async ({ page }) => {
    await page.goto("/queries");
    await sidebarSearch(page).click();
    await paletteInput(page).fill("entities");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(`${ADMIN_URL}/entities`);
    await expect(page.locator("main#main")).toBeFocused();
    await expect(sidebarSearch(page)).not.toBeFocused();
  });

  test("Start a git ingestion run focuses the repository field from another page", async ({ page }) => {
    await page.goto("/queries");
    await runFromPalette(page, "ingestion run");
    await expect(page).toHaveURL(`${ADMIN_URL}/ingestion#run-now`);
    await expect(page.getByRole("textbox", { name: "Repository URL" })).toBeFocused();
  });

  test("Start a git ingestion run focuses the repository field when already on /ingestion", async ({ page }) => {
    await page.goto("/ingestion");
    await runFromPalette(page, "ingestion run");
    await expect(page.getByRole("textbox", { name: "Repository URL" })).toBeFocused();
    await expect(page).toHaveURL(`${ADMIN_URL}/ingestion#run-now`);
  });

  test("hands typed text to the vector page, which shows results in its first render", async ({ page, run }) => {
    const text = `Smoke run: ${run.id} amber-context protocol`;
    await page.goto("/queries");
    const clientSearches = watchClientSearches(page);
    await runFromPalette(page, text);
    await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(text)}`);
    await expect(page.getByPlaceholder("Search the catalogue…")).toHaveValue(text);
    await expect(page.getByTestId("vector-count")).toHaveText(/^\d+ passages? from \d+ documents?$/);
    // The server ran the search; the browser did not have to.
    expect(clientSearches).toEqual([]);
  });

  test("two hand-offs in a row from the vector page each show their own results", async ({ page, run }) => {
    // Lengths far apart, so the query embeddings' token counts differ and the
    // result summaries cannot match by coincidence.
    const first = `Smoke run: ${run.id} amber-context protocol, fee schedule and card limits`;
    const second = run.id;
    await page.goto(`/vectors?q=${encodeURIComponent(first)}`);
    await expect(page.getByPlaceholder("Search the catalogue…")).toHaveValue(first);
    const firstSummary = await queryTokens(page).textContent();

    const clientSearches = watchClientSearches(page);
    await runFromPalette(page, second);
    await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(second)}`);
    await expect(page.getByPlaceholder("Search the catalogue…")).toHaveValue(second);
    await expect(queryTokens(page)).not.toHaveText(firstSummary ?? "");
    expect(clientSearches).toEqual([]);
  });

  test("a repeated hand-off replaces a search typed on the page since", async ({ page, run }) => {
    const handedOff = `Smoke run: ${run.id} amber-context protocol, fee schedule and card limits`;
    await page.goto(`/vectors?q=${encodeURIComponent(handedOff)}`);
    const field = page.getByPlaceholder("Search the catalogue…");
    await expect(field).toHaveValue(handedOff);
    const handedOffSummary = await queryTokens(page).textContent();

    // A search typed on the page is a URL of its own.
    await field.fill(run.id);
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(run.id)}&k=10`);
    await expect(queryTokens(page)).not.toHaveText(handedOffSummary ?? "");

    await runFromPalette(page, handedOff);
    await expect(page).toHaveURL(`${ADMIN_URL}/vectors?q=${encodeURIComponent(handedOff)}`);
    await expect(field).toHaveValue(handedOff);
    await expect(queryTokens(page)).toHaveText(handedOffSummary ?? "");
  });

  test("closes with its Close button, for touch screens with no Esc key", async ({ page }) => {
    await page.goto("/");
    await sidebarSearch(page).click();
    await palette(page).getByRole("button", { name: "Close" }).click();
    await expect(palette(page)).toHaveCount(0);
    await expect(sidebarSearch(page)).toBeFocused();
  });

  test("Keyboard shortcuts from the palette hands back to the opener on Esc", async ({ page }) => {
    await page.goto("/");
    await sidebarSearch(page).click();
    await paletteInput(page).fill("keyboard shortcuts");
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "Keyboard shortcuts" });
    await expect(dialog).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(sidebarSearch(page)).toBeFocused();
  });

  test("hands typed text to the Concepts tab's search", async ({ page }) => {
    await page.goto("/");
    await openPalette(page);
    await paletteInput(page).fill("catalogue");
    await palette(page).getByRole("option", { name: "Find concept “catalogue”" }).click();
    await expect(page).toHaveURL(`${ADMIN_URL}/graph?tab=concepts&search=catalogue`);
    await expect(page.getByPlaceholder("Search concepts", { exact: true })).toHaveValue("catalogue");
  });

  test("hands typed text to the ontology's search", async ({ page }) => {
    await page.goto("/");
    await openPalette(page);
    await paletteInput(page).fill("catalogue");
    await palette(page).getByRole("option", { name: "Find in ontology “catalogue”" }).click();
    await expect(page).toHaveURL(`${ADMIN_URL}/ontology?q=catalogue`);
    await expect(page.getByLabel("Find in ontology").filter({ visible: true })).toHaveValue("catalogue");
  });

  test.describe("signing out", () => {
    test.skip(TEST_AUTH_MODE !== "oidc", "OPENCG_TEST_AUTH_MODE=none: there is no one to sign out");
    test.use({ storageState: { cookies: [], origins: [] } });

    test("Sign out from the palette ends the session at the IdP", async ({ page }) => {
      await page.goto("/");
      await signInThroughIdp(page, USERS.alice.username, USERS.alice.password());
      await page.waitForURL(`${ADMIN_URL}/`);
      await sidebarSearch(page).click();
      await expect(paletteInput(page)).toBeFocused();
      await paletteInput(page).fill("sign out");
      await palette(page).getByRole("option", { name: "Sign out", exact: true }).click();
      await expect(page).toHaveURL((url) => url.href.startsWith(`${OIDC_ISSUER}/`));
      await expect(page.locator("#username")).toBeVisible();
    });
  });

  test("lists no Sign out in none mode", async ({ page }) => {
    test.skip(TEST_AUTH_MODE !== "none", "OPENCG_TEST_AUTH_MODE=oidc: Sign out is offered");
    await page.goto("/");
    await openPalette(page);
    await paletteInput(page).fill("sign out");
    await expect(palette(page).getByRole("option", { name: "Sign out", exact: true })).toHaveCount(0);
  });
});

test.describe("keyboard shortcuts", () => {
  for (const item of GO_TARGETS) {
    test(`G then ${item.goKey.toUpperCase()} goes to ${item.label}`, async ({ page }) => {
      await page.goto(item.href === "/queries" ? "/entities" : "/queries");
      await page.locator("main#main").focus();
      await page.keyboard.press("g");
      await page.keyboard.press(item.goKey);
      await expect(page).toHaveURL((url) => url.pathname === item.href);
    });
  }

  test("/ focuses the vector query without typing a slash", async ({ page }) => {
    await page.goto("/vectors");
    await page.keyboard.press("/");
    const field = page.getByPlaceholder("Search the catalogue…");
    await expect(field).toBeFocused();
    await expect(field).toHaveValue("");
  });

  test("/ focuses the map's concept search on /graph", async ({ page }) => {
    await page.goto("/graph");
    const field = page.getByLabel("Search concepts");
    await expect(field).toBeVisible();
    await page.keyboard.press("/");
    await expect(field).toBeFocused();
    await expect(field).toHaveValue("");
  });

  test("? opens the shortcuts dialog, which lists every shortcut", async ({ page }) => {
    await page.goto("/");
    await page.keyboard.press("?");
    const dialog = page.getByRole("dialog", { name: "Keyboard shortcuts" });
    await expect(dialog).toBeVisible();
    // Grouped as the dialog shows them: Navigation, General, then Candidate review.
    const listed = ["Navigation", "General", "Candidate review"].flatMap((group) =>
      SHORTCUTS.filter((s) => s.group === group).map((s) => s.description),
    );
    await expect(dialog.getByRole("term")).toHaveText(listed);
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
  });

  test("[ collapses the sidebar, and a reload keeps the rail with no console error", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    const aside = page.locator("aside");
    await expect(aside).toHaveCSS("width", "224px");
    await page.keyboard.press("[");
    await expect(aside).toHaveCSS("width", "52px");

    const problems = watchPage(page, ADMIN_URL);
    await page.reload();
    await page.waitForLoadState("networkidle");
    await expect(aside).toHaveCSS("width", "52px");
    await expect(page.locator("main#main")).toHaveCSS("margin-left", "52px");
    // Every console error, as navigation.spec.ts does: the production build
    // reports hydration failures as minified errors (#418), not by name.
    expect(problems.console).toEqual([]);
  });
});

test.describe("single-key safety", () => {
  test("typing ge into the entity source filter does not navigate", async ({ page }) => {
    await page.goto("/entities");
    // The loading state renders a disabled copy of the form until the list streams in.
    const field = page.getByPlaceholder("source (e.g. git)").and(page.locator(":enabled"));
    await field.click();
    await page.keyboard.type("ge");
    await expect(field).toHaveValue("ge");
    await expect(page).toHaveURL((url) => url.pathname === "/entities");
  });

  test("turning single-key shortcuts off survives a reload, and Ctrl+K still works", async ({ page }) => {
    await page.goto("/");
    await page.keyboard.press("?");
    const toggle = page.getByRole("switch", { name: "Single-key shortcuts" });
    await expect(toggle).toBeChecked();
    await toggle.click();
    await expect(toggle).not.toBeChecked();
    await page.keyboard.press("Escape");

    await page.reload();
    await page.locator("main#main").focus();
    await page.keyboard.press("g");
    await page.keyboard.press("e");
    // Give a navigation the chance to start before asserting there was none.
    await page.waitForTimeout(500);
    await expect(page).toHaveURL(`${ADMIN_URL}/`);
    await openPalette(page);
  });
});
