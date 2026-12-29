// Signs in as alice (admin) and bob (reader) through the bundled Keycloak and
// saves their browser states. Unlike e2e/global-setup.ts it applies no test
// overlays and ingests no fixtures: the screenshots are of the demo stack as it is.
import { mkdirSync } from "node:fs";
import path from "node:path";
import { chromium } from "@playwright/test";

import { ADMIN_URL, ALICE_STATE, BOB_STATE, TEST_AUTH_MODE, USERS } from "../env";
import { signInThroughIdp } from "../idp";

async function saveSignedInState(user: "alice" | "bob", file: string): Promise<void> {
  const password = USERS[user].password();
  if (!password) throw new Error(`no password for ${user}: set the OPENCG__IDP__* values in .env.keycloak`);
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

export default async function globalSetup(): Promise<void> {
  if (TEST_AUTH_MODE !== "oidc") {
    throw new Error("the screenshots are taken signed in: run against the demo stack (OPENCG_TEST_AUTH_MODE=oidc)");
  }
  await saveSignedInState("alice", ALICE_STATE);
  await saveSignedInState("bob", BOB_STATE);
}
