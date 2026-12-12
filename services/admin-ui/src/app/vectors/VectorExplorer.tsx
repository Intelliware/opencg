"use client";

import { useState } from "react";
import type { VectorSearchHit } from "@opencg/shared";
import { CostBreakdown } from "@/components/CostBreakdown";
import { CostValue } from "@/components/CostValue";
import { VectorHit } from "@/components/VectorHit";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { VectorSearchResult } from "@/lib/api";
import { PermissionDenied } from "@/components/PermissionDenied";
import { summarizeCost } from "@/lib/cost";
import { checkProxyAuth } from "@/lib/proxy-client";
import { VECTOR_SEARCH_FAILED, VECTOR_TOP_K } from "@/lib/search";

type SearchOutcome =
  | { kind: "ok"; result: VectorSearchResult }
  | { kind: "failed" }
  | { kind: "signin" }
  | { kind: "denied"; action: string };

async function runSearch(query: string, topK: number): Promise<SearchOutcome> {
  const res = await fetch("/api/proxy/search/vector", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ query, top_k: topK }),
  });
  const auth = await checkProxyAuth(res, "run a vector search");
  if (auth.kind !== "ok") return auth;
  if (!res.ok) return { kind: "failed" };
  return { kind: "ok", result: (await res.json()) as VectorSearchResult };
}

/** The search's single embedding call as a provider-usage row (absent on older pipelines). */
function vectorUsage(r: VectorSearchResult) {
  if (!("cost_usd" in r)) return null;
  return [
    {
      provider: r.provider,
      model: r.model,
      tokens_in: r.tokens_in,
      tokens_out: 0,
      cost_usd: r.cost_usd ?? null,
    },
  ];
}

function vectorCost(r: VectorSearchResult) {
  return summarizeCost(r.cost_usd, vectorUsage(r));
}

export interface VectorExplorerProps {
  /** A search the server already ran, from the palette's `?q=` hand-off. */
  initialQuery?: string;
  initialResult?: VectorSearchResult;
  initialError?: string;
  /** The action a 403 named, for the inline permission notice. */
  initialDenied?: string;
  /** `initialQuery` came from a link outside the admin UI, so it was not run. */
  initialHeld?: boolean;
}

export function VectorExplorer({
  initialQuery = "",
  initialResult,
  initialError,
  initialDenied,
  initialHeld = false,
}: VectorExplorerProps = {}) {
  const [query, setQuery] = useState(initialQuery);
  const [held, setHeld] = useState(initialHeld);
  const [topK, setTopK] = useState(VECTOR_TOP_K);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(initialError ?? null);
  const [denied, setDenied] = useState<string | null>(initialDenied ?? null);
  const [response, setResponse] = useState<VectorSearchResult | null>(initialResult ?? null);

  const executeSearch = async (searchQuery: string) => {
    if (!searchQuery.trim()) return;
    setBusy(true);
    setHeld(false);
    setError(null);
    setDenied(null);
    const outcome = await runSearch(searchQuery.trim(), topK);
    setBusy(false);
    if (outcome.kind === "signin") return;
    if (outcome.kind === "denied") {
      setDenied(outcome.action);
      setResponse(null);
      return;
    }
    if (outcome.kind === "failed") {
      setError(VECTOR_SEARCH_FAILED);
      setResponse(null);
      return;
    }
    setResponse(outcome.result);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    await executeSearch(query);
  };

  const onShowNeighbours = async (hit: VectorSearchHit) => {
    const neighbourQuery = hit.snippet || hit.title || hit.entity_id;
    setQuery(neighbourQuery);
    await executeSearch(neighbourQuery);
  };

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
          max={100}
          onChange={(e) => setTopK(Number(e.target.value))}
          className="w-20"
        />
        <Button type="submit" disabled={busy} className={busy ? "cursor-wait" : ""}>
          {busy ? "Searching…" : "Search"}
        </Button>
      </form>

      {held ? (
        <p className="mb-3 text-sm text-fg-muted">
          This search came from a link outside the admin UI, so it hasn&rsquo;t run. Press Search to run it.
        </p>
      ) : null}
      {denied ? <PermissionDenied action={denied} className="mb-3" /> : null}
      {error ? (
        <div className="p-3 text-danger-fg">{error}</div>
      ) : null}

      {response ? (
        <>
          <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <span>
              {response.hits.length} hit{response.hits.length === 1 ? "" : "s"}
            </span>
            <span>
              model: <code>{response.model}</code>
            </span>
            <span>
              provider: <code>{response.provider}</code>
            </span>
            <span>tokens_in: {response.tokens_in}</span>
            <span className="inline-flex items-center gap-1">
              cost: <CostValue summary={vectorCost(response)} compact />
            </span>
          </div>
          {"cost_usd" in response ? (
            <div className="mb-2">
              <CostBreakdown total={response.cost_usd} providers={vectorUsage(response)} />
            </div>
          ) : null}
          <Card className="overflow-hidden">
            {response.hits.length === 0 ? (
              <div className="p-6 text-muted-foreground">No hits.</div>
            ) : (
              response.hits.map((h, i) => (
                <VectorHit
                  key={h.entity_id}
                  hit={h}
                  rank={i + 1}
                  onShowNeighbours={onShowNeighbours}
                />
              ))
            )}
          </Card>
        </>
      ) : null}
    </div>
  );
}
