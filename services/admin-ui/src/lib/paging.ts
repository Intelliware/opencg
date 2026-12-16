// Graph lists page through `?page=` (1-based). There is no "of N": the
// pipeline's `total` counts only a bounded scan window, so `has_more` drives Next.

export const PAGE_SIZE = 50;

/** `?page=` as a page number: 1 for anything missing, below 1 or not a whole number. */
export function parsePage(raw: string | undefined | null): number {
  const page = Number(raw);
  return Number.isInteger(page) && page >= 1 ? page : 1;
}

export function pageOffset(page: number, size = PAGE_SIZE): number {
  return (Math.max(page, 1) - 1) * size;
}

/** `path?query` with `page` set, or removed for page 1. */
export function pageHref(path: string, params: Record<string, string | undefined>, page: number): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "" && key !== "page") qs.set(key, value);
  }
  if (page > 1) qs.set("page", String(page));
  const query = qs.toString();
  return query ? `${path}?${query}` : path;
}
