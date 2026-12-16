import type { Metadata } from "next";

import { VectorExplorer } from "./VectorExplorer";
import { PageHeader } from "@/components/PageHeader";
import { type VectorSearchResult, getReadyz, vectorSearch } from "@/lib/api";
import { PipelineAuthError } from "@/lib/auth/errors";
import { pageRead } from "@/lib/auth/interrupts";
import { currentSession, isOwnNavigation } from "@/lib/auth/request";
import { PAGES } from "@/lib/pages";
import { VECTOR_SEARCH_FAILED, clampTopK } from "@/lib/search";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: PAGES.vectors.title };

interface FirstSearch {
  result?: VectorSearchResult;
  error?: string;
  denied?: string;
}

/**
 * The search in `?q=` and `?k=`, from the form, "More like this" or the
 * palette, run here so its results are in the first render, when the request
 * came from the admin UI. A 403 stays on the page as the inline permission
 * notice; a 401 is left to pageRead, which sends the user to sign in; anything
 * else is shown as a failed search.
 */
function firstSearch(query: string, topK: number): Promise<FirstSearch> {
  return pageRead(async () => {
    try {
      const result = await vectorSearch({ query, top_k: topK });
      return result ? { result } : { error: VECTOR_SEARCH_FAILED };
    } catch (error) {
      if (!(error instanceof PipelineAuthError)) return { error: VECTOR_SEARCH_FAILED };
      if (error.status === 403) return { denied: error.action };
      throw error;
    }
  });
}

const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);

export default async function VectorsPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string | string[]; k?: string | string[] }>;
}) {
  const params = await searchParams;
  const query = first(params.q)?.trim() || undefined;
  const topK = clampTopK(first(params.k));
  // A `?q=` link from another site only fills in the field: the search, and
  // its embedding call, wait for the user to press Search.
  const held = Boolean(query) && !(await isOwnNavigation());
  // The readyz shows the active embedding model in the header before any
  // client-side request fires.
  const [readyz, initial, session] = await Promise.all([
    getReadyz(),
    query && !held ? firstSearch(query, topK) : null,
    currentSession(),
  ]);
  // The caller's own tenant (oidc), else the deployment tenant `/readyz` reports (none mode).
  const tenant = session?.tenant ?? readyz?.tenant ?? "?";
  return (
    <>
      <PageHeader {...PAGES.vectors} />
      {/* Below the header and wrapping, so long model names never widen the page. */}
      <p className="mb-3 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <span>tenant: {tenant}</span>
        <span className="break-all">
          model: <code>{readyz?.embedding_model ?? "unknown"}</code>
        </span>
        <span>dimensions: {readyz?.vector_size ?? "?"}</span>
      </p>
      {/* A new key on every server render, so each search remounts the
          explorer with its own results, even a hand-off of the `q` already in
          the URL while the form shows text typed since. */}
      <VectorExplorer
        key={crypto.randomUUID()}
        initialQuery={query}
        initialTopK={topK}
        initialHeld={held}
        initialResult={initial?.result}
        initialError={initial?.error}
        initialDenied={initial?.denied}
      />
    </>
  );
}
