// Shared by the vector page's server render and VectorExplorer in the browser.
// It has no imports, so a client component can use it without pulling the
// server-only pipeline client into its bundle.

/** How many hits a vector search asks for when the URL gives no `k`. */
export const VECTOR_TOP_K = 10;
export const VECTOR_TOP_K_MAX = 100;

export const VECTOR_SEARCH_FAILED = "Search failed — see pipeline logs.";

/** A `k` from the URL or the form as a whole number in 1–100; anything unreadable is the default. */
export function clampTopK(raw: string | number | null | undefined): number {
  const value = typeof raw === "number" ? raw : Number.parseInt(raw ?? "", 10);
  if (!Number.isFinite(value)) return VECTOR_TOP_K;
  return Math.min(VECTOR_TOP_K_MAX, Math.max(1, Math.trunc(value)));
}

/** The vector page's address for a search, which runs it on the server. */
export function vectorSearchHref(query: string, topK: number): string {
  return `/vectors?q=${encodeURIComponent(query.trim())}&k=${clampTopK(topK)}`;
}
