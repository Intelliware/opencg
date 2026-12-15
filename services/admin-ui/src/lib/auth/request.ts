// Per-request auth helpers for server components and route handlers.
import { cookies, headers } from "next/headers";
import { cache } from "react";

import { authMode } from "./config";
import { PATH_HEADER, SESSION_COOKIE, loadSession, type Session } from "./session";

/** The signed-in session, or null (always null in `none` mode). */
export const currentSession = cache(async (): Promise<Session | null> => {
  if (authMode() === "none") return null;
  const id = (await cookies()).get(SESSION_COOKIE)?.value;
  return loadSession(id);
});

/** `Authorization` header for pipeline calls; empty in `none` mode. */
export async function pipelineAuthHeaders(): Promise<Record<string, string>> {
  const session = await currentSession();
  return session ? { authorization: `Bearer ${session.accessToken}` } : {};
}

export async function currentPath(): Promise<string> {
  return (await headers()).get(PATH_HEADER) ?? "/";
}

/**
 * True when the browser says this page request came from the admin UI itself
 * or from the user (address bar, bookmark, reload). A link on another site, a
 * sibling subdomain or another localhost port is not, and nor is a client that
 * sends no Sec-Fetch-Site. A page GET carries no Origin and passes the proxy's
 * origin check, and the SameSite=Lax cookie rides along on a cross-site
 * top-level navigation, so a page that calls a model on its own must ask this.
 */
export async function isOwnNavigation(): Promise<boolean> {
  const site = (await headers()).get("sec-fetch-site");
  return site === "same-origin" || site === "none";
}
