/**
 * Marks <html> with `data-platform="mac"` or `"other"` before React hydrates,
 * the way next-themes sets the theme class. `Kbd` renders the labels for both
 * platforms and CSS shows the matching one, so React never sees text that
 * differs between the server and the client (design D6).
 *
 * It runs inline in the document head, so it is plain ES5 and guards every
 * property it reads.
 */
export const PLATFORM_SCRIPT = `(function(){try{var n=navigator,p=(n.userAgentData&&n.userAgentData.platform)||n.platform||n.userAgent||"";document.documentElement.setAttribute("data-platform",/mac|iphone|ipad|ipod/i.test(p)?"mac":"other")}catch(e){}})();`;
