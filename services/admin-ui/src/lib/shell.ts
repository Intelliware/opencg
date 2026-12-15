/**
 * The app shell's measurements and the one piece of state it keeps across
 * reloads. The collapsed state lives in a cookie rather than localStorage so
 * the server render already knows it; a localStorage read happens after
 * hydration, which would mismatch the markup React sent (design D4).
 */
export const SIDEBAR_COOKIE = "opencg_sidebar";

/** The content element: the skip link's target, and where focus lands after a palette navigation. */
export const MAIN_ID = "main";

export interface ShellUser {
  /** The signed-in principal (preferred_username, or sub). */
  principal: string;
  roles: string[];
  /** The caller's tenant (`oidc` mode, when the tenant claim is configured). */
  tenant?: string;
}

/**
 * The shell renders one hidden sign-out form, which the user menu and the
 * command palette submit. `POST /api/auth/signout` answers with a cross-origin
 * redirect to the IdP, which only a real form post can follow (design D4).
 */
export const SIGNOUT_FORM_ID = "signout-form";

export function submitSignOut(): void {
  document.querySelector<HTMLFormElement>(`#${SIGNOUT_FORM_ID}`)?.requestSubmit();
}

/** A year: the choice is a preference, not a session. */
const COOKIE_MAX_AGE = 60 * 60 * 24 * 365;

export const SIDEBAR_WIDTH = "224px";
export const SIDEBAR_RAIL = "52px";

export function isCollapsedCookie(value: string | undefined): boolean {
  return value === "collapsed";
}

/**
 * The sidebar's width, and so the content's left offset at 768 px and wider.
 * Below that the sidebar is a drawer and the content has no offset, which the
 * `md:` prefix on the margin handles rather than this value.
 */
export function shellOffset(collapsed: boolean): string {
  return collapsed ? SIDEBAR_RAIL : SIDEBAR_WIDTH;
}

export function writeCollapsedCookie(collapsed: boolean): void {
  const value = collapsed ? "collapsed" : "expanded";
  document.cookie = `${SIDEBAR_COOKIE}=${value}; path=/; max-age=${COOKIE_MAX_AGE}; samesite=lax`;
}
