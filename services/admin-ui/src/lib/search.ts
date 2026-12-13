// Shared by the vector page's server render and VectorExplorer in the browser.
// It has no imports, so a client component can use it without pulling the
// server-only pipeline client into its bundle.

/** How many hits a vector search asks for until the user changes it. */
export const VECTOR_TOP_K = 20;

export const VECTOR_SEARCH_FAILED = "Search failed — see pipeline logs.";
