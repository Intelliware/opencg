import type { Locator, Page } from "@playwright/test";

/**
 * The user menu's trigger, which is named for the mode: the signed-in
 * principal, or a plain statement that there is none. Exactly one button
 * carries that name, so a spec that leaves out the principal still gets one
 * element whichever mode the stack is in.
 */
export function userMenuTrigger(page: Page, principal?: string): Locator {
  return principal
    ? page.getByLabel(`Signed in as ${principal}`)
    : page.getByRole("button", { name: /^(Signed in as .+|Local mode, not signed in)$/ });
}

/** Opens the user menu and returns it. Sign out, the theme and help live inside. */
export async function openUserMenu(page: Page, principal?: string): Promise<Locator> {
  await userMenuTrigger(page, principal).click();
  return page.getByRole("menu");
}
