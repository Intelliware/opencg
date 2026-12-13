import { mkdirSync } from "node:fs";
import path from "node:path";
import { chromium } from "@playwright/test";

import {
  ADMIN_URL,
  ALICE_STATE,
  BOB_STATE,
  CAROL_STATE,
  DAVE_STATE,
  OIDC_ISSUER,
  PIPELINE_URL,
  TEST_AUTH_MODE,
  USERS,
} from "./env";
import { fixture } from "./fixture-cli";
import { signInThroughIdp } from "./idp";

async function waitFor(url: string, timeoutMs = 180_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let last = "";
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
      last = `HTTP ${res.status}`;
    } catch (error) {
      last = String(error);
    }
    await new Promise((resolve) => setTimeout(resolve, 2_000));
  }
  throw new Error(`${url} not ready after ${timeoutMs / 1000}s (${last}); is the stack up (make up-d)?`);
}

/** Sign in through the Keycloak login page and save the browser's storage state. */
async function saveSignedInState(user: keyof typeof USERS, file: string): Promise<void> {
  const password = USERS[user].password();
  if (!password) throw new Error(`no password for ${user}: set the OPENCG__IDP__* values from .env.keycloak.example in .env.keycloak`);
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ baseURL: ADMIN_URL });
    const page = await context.newPage();
    await page.goto("/");
    await signInThroughIdp(page, USERS[user].username, password);
    await page.waitForURL(`${ADMIN_URL}/`);
    await page.getByLabel(`Signed in as ${USERS[user].username}`).waitFor();
    mkdirSync(path.dirname(file), { recursive: true });
    await context.storageState({ path: file });
  } finally {
    await browser.close();
  }
}

export default async function globalSetup() {
  const stamp = new Date().toISOString().replace(/\D/g, "").slice(0, 14);
  const runId = `e2e-${stamp}-${process.pid}`;
  const uiRunId = `${runId}-ui`;
  // A confidential:legal copy for the graph entitlement checks (oidc mode only).
  const legalRunId = `${runId}-legal`;
  // A copy ingested for tenant acme, which dave (acme) sees and the others do not (oidc mode only).
  const acmeRunId = `${runId}-acme`;

  const teardown = async () => {
    fixture("remove", runId);
    fixture("remove", uiRunId);
    if (TEST_AUTH_MODE === "oidc") {
      fixture("remove", legalRunId);
      fixture("remove", acmeRunId);
    }
    if (process.env.E2E_KEEP_OVERLAY !== "1") fixture("restore");
  };

  console.log(`[e2e] run ${runId}: applying the smoke + e2e overlays (auth mode ${TEST_AUTH_MODE})`);
  try {
    fixture("up");
    const ready = [waitFor(`${PIPELINE_URL}/readyz`), waitFor(`${ADMIN_URL}/api/healthz`)];
    if (TEST_AUTH_MODE === "oidc") ready.push(waitFor(`${OIDC_ISSUER}/.well-known/openid-configuration`));
    await Promise.all(ready);

    if (TEST_AUTH_MODE === "oidc") {
      console.log(`[e2e] signing in through ${OIDC_ISSUER} as alice (admin), bob (reader), carol (reader, legal) and dave (admin, tenant acme)`);
      await saveSignedInState("alice", ALICE_STATE);
      await saveSignedInState("bob", BOB_STATE);
      await saveSignedInState("carol", CAROL_STATE);
      await saveSignedInState("dave", DAVE_STATE);
    }

    // Prune what earlier smoke and e2e runs left, so their identical copies don't
    // crowd this run's lookups. Output arrives when it finishes (spawnSync).
    console.log("[e2e] pruning earlier smoke fixture copies");
    console.log(fixture("prune").trim());
    fixture("create", runId);
    const summary = fixture("ingest", runId);
    if (!/Ingested \d+ files \/ [1-9]\d* chunks/.test(summary)) {
      throw new Error(`fixture ingest produced no chunks:\n${summary}`);
    }
    // A second copy for ingestion.spec.ts to ingest through the UI, so that run
    // never touches the entities the other specs assert on.
    fixture("create", uiRunId);

    if (TEST_AUTH_MODE === "oidc") {
      fixture("create", legalRunId);
      const legal = fixture("ingest", legalRunId, "stub", "confidential:legal");
      if (!/Ingested \d+ files \/ [1-9]\d* chunks/.test(legal)) {
        throw new Error(`confidential:legal fixture ingest produced no chunks:\n${legal}`);
      }
      process.env.E2E_LEGAL_RUN_ID = legalRunId;

      fixture("create", acmeRunId);
      const acme = fixture("ingest", acmeRunId, "stub", "internal", "acme");
      if (!/Ingested \d+ files \/ [1-9]\d* chunks/.test(acme)) {
        throw new Error(`acme fixture ingest produced no chunks:\n${acme}`);
      }
      process.env.E2E_ACME_RUN_ID = acmeRunId;
    }
  } catch (error) {
    // Playwright runs no teardown when global setup throws, so a failed setup
    // would otherwise leave the stack on the test overlays.
    console.error("[e2e] setup failed; removing this run's fixture copies and restoring the stack");
    try {
      await teardown();
    } catch (cleanupError) {
      console.error(`[e2e] could not restore the stack: ${String(cleanupError)}`);
    }
    throw error;
  }

  process.env.E2E_RUN_ID = runId;
  process.env.E2E_UI_RUN_ID = uiRunId;

  return teardown;
}
