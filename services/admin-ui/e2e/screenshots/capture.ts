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
/** A small fixed set of realistic questions, so the queries list shows varied rows. The first one also feeds the audit-trail shot. */
const QUESTIONS = [
  "What fees does Juniper Bay charge on a personal banking account?",
  "What is the cut-off time for same-day wire transfers?",
  "At what amount does a payment trigger a manual fraud review?",
  "Can a customer send a real-time payment above CAD 25,000?",
  "How does a customer make a complaint and how long does it take to resolve?",
  "How are non-sufficient-funds fees reversed?",
];
const FIXED_QUESTION = QUESTIONS[0];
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

/** Network idle, but only as a courtesy: a page that polls (chat, agent) never goes idle, and its ready marker still gates the shot. */
const settleNetwork = (page: Page) => page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => undefined);

/** A stack reached through a tunnel shows its public host on /connect and /help; the guide shows a neutral one. */
async function maskTunnelHosts(page: Page): Promise<void> {
  await page.evaluate(() => {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      node.nodeValue = (node.nodeValue ?? "").replace(/https:\/\/[a-z0-9-]+\.ngrok[a-z.-]*/g, "https://opencg.example.com");
    }
  });
}

async function capture(page: Page, name: string, ready: () => Promise<unknown>, opts: { denied?: boolean } = {}): Promise<void> {
  await settleNetwork(page);
  await ready();
  await assertHealthy(page, name, opts);
  await settleNetwork(page);
  await waitForStill(page);
  await maskTunnelHosts(page);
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
    // The queries the queries pages show: fixed questions as a fixed demo persona, each
    // skipped if the recent audit log already has it (the log is append-only).
    const recent = await pipelineJson<{ items: { query: string | null }[] }>(token, "/audit/recent?limit=200");
    const seen = new Set(recent.items.map((row) => row.query));
    for (const question of QUESTIONS.filter((q) => !seen.has(q))) {
      await pipelineJson(token, "/retrieve", {
        method: "POST",
        body: JSON.stringify({
          correlation_id: `screenshots-${Date.now()}`,
          // Ignored in oidc mode (the pipeline reads identity from the token), but the request schema still requires it.
          identity: { principal: "local-dev", roles: ["admin", "reader"], tenant: "default" },
          tool: "retrieve_for_context",
          query: question,
          top_k: 10,
          token_budget: 2000,
        }),
      });
    }
    // The entity, found by title, paging through the list.
    for (let offset = 0, total = 1; offset < total && !entityId; offset += 200) {
      const page = await pipelineJson<{ items: { entity_id: string; title: string | null }[]; total: number }>(
        token,
        `/entities?limit=200&offset=${offset}`,
      );
      total = page.total;
      entityId = page.items.find((item) => item.title === ENTITY_TITLE)?.entity_id ?? "";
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
    // Frame a concept (preferably one whose name matches CONCEPT_SEARCH) that has 8 to 15 neighbours at depth 1, so the map
    // is a readable neighbourhood: neither a lone node nor a hairball. Fresh extractions are all candidates, so show those.
    const token = pipelineToken();
    const degree = new Map<string, number>();
    for (let offset = 0, total = 1; offset < total; offset += 200) {
      const edges = await pipelineJson<{ items: { from_concept_id: string; to_concept_id: string }[]; total: number }>(
        token,
        `/graph/edges?limit=200&offset=${offset}`,
      );
      total = edges.total;
      for (const e of edges.items) {
        degree.set(e.from_concept_id, (degree.get(e.from_concept_id) ?? 0) + 1);
        degree.set(e.to_concept_id, (degree.get(e.to_concept_id) ?? 0) + 1);
      }
    }
    const matcher = new RegExp(CONCEPT_SEARCH, "i");
    let conceptId = "";
    let fallbackId = "";
    const closer = (id: string, best: string) => !best || Math.abs((degree.get(id) ?? 0) - 10) < Math.abs((degree.get(best) ?? 0) - 10);
    for (let offset = 0, total = 1; offset < total; offset += 200) {
      const concepts = await pipelineJson<{ items: { concept_id: string; name: string }[]; total?: number }>(
        token,
        `/graph/concepts?limit=200&offset=${offset}`,
      );
      total = concepts.total ?? 0;
      for (const c of concepts.items) {
        const d = degree.get(c.concept_id) ?? 0;
        // A readable neighbourhood: 8 to 15 neighbours, the closest to 10 among matching names.
        if (d < 8 || d > 15) continue;
        if (closer(c.concept_id, fallbackId)) fallbackId = c.concept_id;
        if (matcher.test(c.name) && closer(c.concept_id, conceptId)) conceptId = c.concept_id;
      }
      if (concepts.items.length === 0) break;
    }
    // A fresh extraction may leave no matching name well connected; then frame the best-connected concept of any name.
    conceptId = conceptId || fallbackId;
    if (!conceptId) throw new Error("graph map: no concept has 8 to 15 neighbours (is the corpus ingested and extracted?)");
    await page.goto(`/graph?tab=map&focus=${conceptId}&depth=1&candidates=1`);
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

  test("an entity without Edit", async ({ page }) => {
    // The entity id comes from alice's pass; a reader sees the same page without its admin actions.
    test.skip(!entityId, "the entity lookup runs in alice's tests");
    await page.goto(`/entities/${entityId}`);
    await expect(page.getByLabel("Signed in as bob").first()).toBeVisible();
    await capture(page, "entity-detail-reader", () => expect(heading(page, ENTITY_TITLE)).toBeVisible());
  });
});
