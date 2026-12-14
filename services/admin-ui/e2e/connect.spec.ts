import { TEST_AUTH_MODE } from "./env";
import { expect, test } from "./fixtures";

test("the sidebar's Connect link opens the connection page with the endpoint", async ({ page }) => {
  await page.goto("/");
  await page.locator("aside").getByRole("link", { name: "Connect", exact: true }).click();
  await expect(page).toHaveURL(/\/connect$/);
  await expect(page.getByRole("heading", { name: "Connect an AI tool", level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: "Claude Code command" })).toContainText("claude mcp add --transport http opencg");
});

test("a client in the URL opens its tab, and switching tabs rewrites the URL without history", async ({ page }) => {
  await page.goto("/connect?client=vscode");
  await expect(page.getByRole("tab", { name: "VS Code" })).toHaveAttribute("aria-selected", "true");
  const install = page.getByRole("link", { name: "Install in VS Code", exact: true });
  const href = (await install.getAttribute("href")) ?? "";
  expect(href.startsWith("vscode:mcp/install?")).toBe(true);
  expect(JSON.parse(decodeURIComponent(href.split("?")[1]))).toMatchObject({ name: "opencg", type: "http" });

  const length = await page.evaluate(() => window.history.length);
  await page.getByRole("tab", { name: "Cursor" }).click();
  await expect(page).toHaveURL(/\/connect\?client=cursor$/);
  expect(await page.evaluate(() => window.history.length)).toBe(length);
  await expect(page.getByRole("link", { name: "Add to Cursor" })).toHaveAttribute(
    "href",
    /^cursor:\/\/anysphere\.cursor-deeplink\/mcp\/install\?name=opencg&config=/,
  );
});

test("the copy button copies the snippet", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/connect?client=cursor");
  await page.getByRole("button", { name: "Copy Cursor configuration" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Cursor configuration copied" })).toBeAttached();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(JSON.parse(copied).mcpServers.opencg.url).toMatch(/\/mcp$/);
});

test("claude.ai's button explains why a local endpoint can't be added", async ({ page }) => {
  await page.goto("/connect?client=claude-ai");
  await expect(page.getByText("claude.ai can’t reach this address.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add to Claude" })).toHaveAttribute("aria-disabled", "true");
});

test.describe("signed in", () => {
  test.skip(TEST_AUTH_MODE !== "oidc", "the client ID fields belong to signed-in mode");

  test("a client ID fills in every configuration and stays in the browser", async ({ page }) => {
    const requests: string[] = [];
    page.on("request", (request) => requests.push(`${request.url()} ${request.postData() ?? ""}`));
    await page.goto("/connect");
    await page.getByText("My administrator gave me a client ID").click();
    await page.getByRole("textbox", { name: "Client ID" }).fill("opencg-e2e-client");
    await page.getByRole("textbox", { name: "Callback port" }).fill("33418");
    await expect(page.getByRole("region", { name: "Claude Code command" })).toContainText(
      "--client-id opencg-e2e-client --callback-port 33418",
    );
    await expect(page.getByText("http://localhost:33418/callback")).toBeVisible();
    await page.getByRole("tab", { name: "VS Code" }).click();
    await expect(page.getByRole("region", { name: "VS Code configuration" })).toContainText('"clientId": "opencg-e2e-client"');
    expect(page.url()).not.toContain("opencg-e2e-client");
    expect(requests.filter((line) => line.includes("opencg-e2e-client"))).toEqual([]);
  });
});
