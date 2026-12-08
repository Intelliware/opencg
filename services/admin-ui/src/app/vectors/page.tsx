import { VectorExplorer } from "./VectorExplorer";
import { type VectorSearchResult, getReadyz, vectorSearch } from "@/lib/api";
import { PipelineAuthError } from "@/lib/auth/errors";
import { pageRead } from "@/lib/auth/interrupts";
import { VECTOR_SEARCH_FAILED, VECTOR_TOP_K } from "@/lib/search";

export const dynamic = "force-dynamic";

interface FirstSearch {
  result?: VectorSearchResult;
  error?: string;
  denied?: string;
}

/**
 * The search the palette handed over with `?q=`, run here so its results are
 * in the first render (design D5). A 403 stays on the page as the inline
 * permission notice; a 401 is left to pageRead, which sends the user to sign
 * in; anything else is shown as a failed search.
 */
function firstSearch(query: string): Promise<FirstSearch> {
  return pageRead(async () => {
    try {
      const result = await vectorSearch({ query, top_k: VECTOR_TOP_K });
      return result ? { result } : { error: VECTOR_SEARCH_FAILED };
    } catch (error) {
      if (!(error instanceof PipelineAuthError)) return { error: VECTOR_SEARCH_FAILED };
      if (error.status === 403) return { denied: error.action };
      throw error;
    }
  });
}

export default async function VectorsPage({ searchParams }: { searchParams: Promise<{ q?: string | string[] }> }) {
  const { q: raw } = await searchParams;
  const query = (Array.isArray(raw) ? raw[0] : raw)?.trim() || undefined;
  // The readyz shows the active embedding model in the header before any
  // client-side request fires.
  const [readyz, initial] = await Promise.all([getReadyz(), query ? firstSearch(query) : null]);
  return (
    <section>
      <header className="mb-3 flex items-baseline gap-3">
        <h1 className="m-0">Vector search</h1>
        <span className="text-xs text-muted-foreground">
          tenant: {readyz?.tenant ?? "?"}
        </span>
        <span className="text-xs text-muted-foreground">
          model: <code>{readyz?.embedding_model ?? "unknown"}</code>
        </span>
        <span className="text-xs text-muted-foreground">
          dimensions: {readyz?.vector_size ?? "?"}
        </span>
      </header>
      <p className="mt-0 text-muted-foreground">
        Search the embedded catalogue. Every request reuses the pipeline&apos;s
        embeddings client; vector search is admin-only and does not write an
        audit row.
      </p>
      {/* Keyed by the query, so a second hand-off while on this page remounts
          the explorer with its own results rather than keeping the last ones. */}
      <VectorExplorer
        key={query ?? ""}
        initialQuery={query}
        initialResult={initial?.result}
        initialError={initial?.error}
        initialDenied={initial?.denied}
      />
    </section>
  );
}
