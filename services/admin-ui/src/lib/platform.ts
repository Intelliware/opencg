/**
 * Marks <html> with `data-platform="mac"` or `"other"`. `Kbd` renders the
 * labels for both platforms and CSS shows the matching one, so React never
 * sees text that differs between the server and the client (design D6).
 *
 * It must stay self-contained: it is also serialised into PLATFORM_SCRIPT.
 */
export function markPlatform(): void {
  try {
    const nav = navigator as Navigator & { userAgentData?: { platform?: string } };
    const platform = nav.userAgentData?.platform || nav.platform || nav.userAgent || "";
    document.documentElement.setAttribute("data-platform", /mac|iphone|ipad|ipod/i.test(platform) ? "mac" : "other");
  } catch {
    // No navigator (an unusual embedding): the CSS default label applies.
  }
}

/**
 * markPlatform as an inline script for the document head, where it runs
 * before React hydrates, the way next-themes sets the theme class.
 */
export const PLATFORM_SCRIPT = `(${markPlatform.toString()})();`;
