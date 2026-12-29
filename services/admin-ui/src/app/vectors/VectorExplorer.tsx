"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { PermissionDenied } from "@/components/PermissionDenied";
import { SearchUsage } from "@/components/SearchUsage";
import { VectorResultGroup, groupHitsByDocument, passageCountLine } from "@/components/VectorResultGroup";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { VectorSearchResult } from "@/lib/api";
import { VECTOR_TOP_K, VECTOR_TOP_K_MAX, clampTopK, vectorSearchHref } from "@/lib/search";

export interface VectorExplorerProps {
  /** The search in the URL's `q`, which the server ran unless it was held. */
  initialQuery?: string;
  /** The URL's `k`, already clamped. */
  initialTopK?: number;
  initialResult?: VectorSearchResult;
  initialError?: string;
  /** The action a 403 named, for the inline permission notice. */
  initialDenied?: string;
  /** `initialQuery` came from a link outside the admin UI, so it was not run. */
  initialHeld?: boolean;
}

export function VectorExplorer({
  initialQuery = "",
  initialTopK = VECTOR_TOP_K,
  initialResult,
  initialError,
  initialDenied,
  initialHeld = false,
}: VectorExplorerProps = {}) {
  const router = useRouter();
  const [query, setQuery] = useState(initialQuery);
  const [topK, setTopK] = useState(String(initialTopK));
  const [pending, startTransition] = useTransition();

  // Every search is a navigation, so the server runs it and Back returns to the one before.
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    startTransition(() => router.push(vectorSearchHref(query, clampTopK(topK))));
  };

  const response = initialResult ?? null;
  const groups = response ? groupHitsByDocument(response.hits) : [];

  return (
    <div>
      <form onSubmit={submit} className="mb-3 flex flex-wrap items-center gap-2">
        <Input
          name="query"
          aria-label="Search the catalogue"
          data-page-search
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search the catalogue…"
          className="min-w-0 flex-1 basis-56"
        />
        <Input
          type="number"
          name="top_k"
          aria-label="Number of results"
          value={topK}
          min={1}
          max={VECTOR_TOP_K_MAX}
          onChange={(e) => setTopK(e.target.value)}
          className="w-20"
        />
        <Button type="submit" disabled={pending} className={pending ? "cursor-wait" : ""}>
          {pending ? "Searching…" : "Search"}
        </Button>
      </form>

      {initialHeld ? (
        <p className="mb-3 text-sm text-fg-muted">
          This search came from a link outside the admin UI, so it hasn&rsquo;t run. Press Search to run it.
        </p>
      ) : null}
      {initialDenied ? <PermissionDenied action={initialDenied} className="mb-3" /> : null}
      {initialError ? <div className="p-3 text-danger-fg">{initialError}</div> : null}

      {response ? (
        <>
          <p className="mb-2 text-xs text-muted-foreground" data-testid="vector-count">
            {passageCountLine(response.hits.length, groups.length)}
          </p>
          <SearchUsage
            model={response.model}
            provider={response.provider}
            tokensIn={response.tokens_in}
            costUsd={"cost_usd" in response ? (response.cost_usd ?? null) : undefined}
            className="mb-3"
          />
          <Card className="overflow-hidden">
            {groups.length === 0 ? (
              <div className="p-6 text-muted-foreground">No passages match this search.</div>
            ) : (
              groups.map((group) => (
                <VectorResultGroup key={group.documentId} group={group} topK={initialTopK} />
              ))
            )}
          </Card>
        </>
      ) : null}
    </div>
  );
}
