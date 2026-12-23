// Captures the admin UI guide's screenshots into docs/images/admin-ui/ (repo
// root), overwriting. Run with `make screenshots` against a demo stack that has
// the Juniper Bay corpus loaded. The file is capture.ts, not *.spec.ts, so the
// e2e suite's default testMatch never picks it up.
//
// Records are chosen by content, never by ID: the query is created here, the
// entity is found by title, the concept by name.
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

import { ALICE_STATE, BOB_STATE, OIDC_ISSUER, PIPELINE_URL, REPO_ROOT } from "../env";
import { waitForStill } from "../settle";

const OUT_DIR = path.join(REPO_ROOT, "docs/images/admin-ui");
const FIXED_QUESTION = "What fees does Juniper Bay charge on a personal banking account?";
const VECTOR_QUERY = "personal banking account monthly fees";
const ENTITY_TITLE = "Personal Banking Fee Guide";
/** Concept search term; the first concept it finds frames the map. Override with SCREENSHOT_CONCEPT. */
const CONCEPT_SEARCH = process.env.SCREENSHOT_CONCEPT ?? "fee";
/** A demo service account that sees every division, so the query and the entity are always found. */
const PIPELINE_CLIENT = process.env.SCREENSHOT_CLIENT ?? "opencg-demo-compliance";

test.describe.configure({ mode: "serial" });

/** Throws, naming the page, if it shows a sign-in screen, a 404, an error boundary or (unless expected) access denied. */
async function assertHealthy(page: Page, name: string, opts: { denied?: boolean } = {}): Promise<void> {
  const fail = (why: string) => {
    throw new Error(`screenshot "${name}" (${page.url()}): ${why}`);
  };
  if (page.url().startsWith(`${OIDC_ISSUER}/`)) fail("redirected to the sign-in page (not signed in)");
  if (await page.getByRole("button", { name: "Local mode, not signed in" }).count()) fail("shows the unauthenticated banner/menu");
  if (await page.getByRole("heading", { name: "We couldn't find that page" }).count()) fail("shows the not-found page");
  if (await page.getByRole("heading", { name: "Couldn't load this page" }).count()) fail("shows the error boundary");
  const denied = (await page.getByRole("heading", { name: "Access denied" }).count()) > 0;
  if (denied && !opts.denied) fail("shows Access denied");
  if (!denied && opts.denied) fail("expected Access denied, the page rendered");
}

async function capture(page: Page, name: string, ready: () => Promise<unknown>, opts: { denied?: boolean } = {}): Promise<void> {
  await page.waitForLoadState("networkidle");
  await ready();
  await assertHealthy(page, name, opts);
  await page.waitForLoadState("networkidle");
  await waitForStill(page);
  mkdirSync(OUT_DIR, { recursive: true });
  await page.screenshot({ path: path.join(OUT_DIR, `${name}.png`) });
}

const heading = (page: Page, title: string) => page.getByRole("heading", { name: title, exact: true }).first();

/** A client-credentials token for a demo service account, read through the demo scripts (never printed). */
function pipelineToken(): string {
  return execFileSync(path.join(REPO_ROOT, "demo/scripts/client-token.sh"), [PIPELINE_CLIENT], {
    encoding: "utf8",
    cwd: REPO_ROOT,
  }).trim();
}

async function pipelineJson<T>(token: string, route: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${PIPELINE_URL}${route}`, {
    ...init,
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
  });
  if (!res.ok) throw new Error(`${route} -> HTTP ${res.status}`);
  return (await res.json()) as T;
}

let entityId = "";

test.describe("as alice (admin)", () => {
  test.use({ storageState: ALICE_STATE });

  test.beforeAll(async () => {
    const token = pipelineToken();
    // The query the queries pages show: a fixed question as a fixed demo persona.
    await pipelineJson(token, "/retrieve", {
      method: "POST",
      body: JSON.stringify({
        correlation_id: `screenshots-${Date.now()}`,
        tool: "retrieve_for_context",
        query: FIXED_QUESTION,
        top_k: 10,
        token_budget: 2000,
      }),
    });
    // The entity, found by title.
    for (let offset = 0; offset < 4000 && !entityId; offset += 200) {
      const page = await pipelineJson<{ items: { entity_id: string; title: string | null }[] }>(
        token,
        `/entities?limit=200&offset=${offset}`,
      );
      entityId = page.items.find((item) => item.title === ENTITY_TITLE)?.entity_id ?? "";
      if (page.items.length < 200) break;
    }
    if (!entityId) throw new Error(`no entity titled "${ENTITY_TITLE}": is the Juniper Bay corpus loaded (make demo-seed)?`);
  });

  test("overview", async ({ page }) => {
    await page.goto("/");
    await capture(page, "overview", () => expect(heading(page, "Overview")).toBeVisible());
  });

  test("queries list and one audit trail", async ({ page }) => {
    await page.goto("/queries");
    const row = page.getByRole("link").filter({ hasText: FIXED_QUESTION }).first();
    await capture(page, "queries", () => expect(row).toBeVisible());
    await row.click();
    await page.waitForURL(/\/queries\/\d+$/);
    await capture(page, "query-detail", () => expect(page.getByRole("heading", { name: /^Audit #\d+$/ })).toBeVisible());
  });

  test("vectors", async ({ page }) => {
    await page.goto("/vectors");
    await page.getByPlaceholder("Search the catalogue…").fill(VECTOR_QUERY);
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await capture(page, "vectors", () => expect(page.getByText(/^\d+ hits?$/)).toBeVisible());
  });

  test("entities list and the fee guide", async ({ page }) => {
    await page.goto("/entities");
    await capture(page, "entities", () => expect(page.getByText(/ matching · showing /)).toBeVisible());
    await page.goto(`/entities/${entityId}`);
    await capture(page, "entity-detail", () => expect(heading(page, ENTITY_TITLE)).toBeVisible());
  });

  test("graph map", async ({ page }) => {
    await page.goto(`/graph?tab=concepts&search=${encodeURIComponent(CONCEPT_SEARCH)}`);
    await expect(heading(page, "Knowledge graph")).toBeVisible();
    const link = page.getByRole("link", { name: new RegExp(CONCEPT_SEARCH, "i") }).filter({ hasNot: page.locator("nav") }).first();
    await expect(link, `a concept matching "${CONCEPT_SEARCH}"`).toBeVisible();
    const href = await link.getAttribute("href");
    const conceptId = new URL(href ?? "", "http://x").searchParams.get("concept") ?? new URL(href ?? "", "http://x").searchParams.get("concept_id");
    if (!conceptId) throw new Error(`graph map: the concept link ${href} carries no concept id`);
    await page.goto(`/graph?tab=map&focus=${conceptId}&depth=2`);
    const canvas = page.locator("canvas").first();
    await capture(page, "graph", async () => {
      await expect(canvas).toBeVisible();
      // The force layout is settled once two canvas captures a moment apart are identical.
      let previous = "";
      await expect
        .poll(async () => {
          const now = (await canvas.screenshot()).toString("base64");
          const same = now === previous;
          previous = now;
          return same;
        }, { timeout: 30_000, intervals: [750] })
        .toBe(true);
    });
  });

  test("ingestion", async ({ page }) => {
    await page.goto("/ingestion");
    await capture(page, "ingestion", () => expect(heading(page, "Connectors")).toBeVisible());
  });

  test("chat and agent (empty forms, no model call)", async ({ page }) => {
    await page.goto("/chat");
    await capture(page, "chat", () => expect(heading(page, "Chat")).toBeVisible());
    await page.goto("/agent");
    await capture(page, "agent", () => expect(heading(page, "Agent")).toBeVisible());
  });

  test("connect and help", async ({ page }) => {
    await page.goto("/connect");
    await capture(page, "connect", () => expect(heading(page, "Connect an AI tool")).toBeVisible());
    await page.goto("/help");
    await capture(page, "help", () => expect(heading(page, "Help and status")).toBeVisible());
  });
});

test.describe("as bob (reader)", () => {
  test.use({ storageState: BOB_STATE });

  test("vector search is admin-only", async ({ page }) => {
    await page.goto("/vectors");
    await expect(page.getByLabel("Signed in as bob").first()).toBeVisible();
    await capture(page, "vectors-reader", () => expect(heading(page, "Access denied")).toBeVisible(), { denied: true });
  });

  test("an entity without Edit", async ({ page }) => {
    // The entity id comes from alice's pass; a reader sees the same page without its admin actions.
    test.skip(!entityId, "the entity lookup runs in alice's tests");
    await page.goto(`/entities/${entityId}`);
    await expect(page.getByLabel("Signed in as bob").first()).toBeVisible();
    await capture(page, "entity-detail-reader", () => expect(heading(page, ENTITY_TITLE)).toBeVisible());
  });
});
