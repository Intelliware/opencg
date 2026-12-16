"use client";

import type { ConceptListItem } from "@opencg/shared";
import { useEffect, useState } from "react";
import { Input } from "@/components/ui/input";
import { isPolicyUnavailable } from "@/lib/policy";
import { checkProxyAuth } from "@/lib/proxy-client";

export function ConceptSearch({
  onSelect,
  inputClassName = "w-48",
  label = "Search concepts",
}: {
  onSelect: (conceptId: string, concept: ConceptListItem) => void;
  inputClassName?: string;
  label?: string;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ConceptListItem[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);
  const [policyUnavailable, setPolicyUnavailable] = useState(false);

  useEffect(() => {
    const q = query.trim();
    if (!q) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- resets the debounced search when the query is emptied
      setResults([]);
      setSearched(false);
      setOpen(false);
      return;
    }
    let active = true;
    setLoading(true);
    const timer = setTimeout(() => {
      fetch(`/api/proxy/graph/concepts?search=${encodeURIComponent(q)}&limit=10`, { cache: "no-store" })
        .then(async (r) => {
          if (r.status === 401) await checkProxyAuth(r, "search concepts");
          const unavailable = await isPolicyUnavailable(r);
          return { unavailable, data: r.ok ? await r.json() : { items: [] } };
        })
        .then(({ unavailable, data }) => {
          if (!active) return;
          setPolicyUnavailable(unavailable);
          setResults(unavailable ? [] : (data.items ?? []));
          setSearched(true);
          setOpen(true);
        })
        .catch(() => active && setResults([]))
        .finally(() => active && setLoading(false));
    }, 250);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [query]);

  function choose(concept: ConceptListItem) {
    onSelect(concept.concept_id, concept);
    setQuery("");
    setResults([]);
    setOpen(false);
    setSearched(false);
  }

  return (
    <div className="relative">
      <Input
        aria-label={label}
        data-page-search
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        onFocus={() => results.length && setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(event) => event.key === "Escape" && setOpen(false)}
        placeholder="Search concepts…"
        className={inputClassName}
      />
      {open ? (
        <ul aria-label="Matching concepts" className="absolute z-10 mt-1 max-h-64 w-64 overflow-auto rounded-md border bg-popover text-sm shadow-md">
          {results.length ? (
            results.map((concept) => (
              <li key={concept.concept_id}>
                <button
                  type="button"
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => choose(concept)}
                  className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-accent"
                >
                  <span className="min-w-0 truncate">{concept.name}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">{concept.state}</span>
                </button>
              </li>
            ))
          ) : searched && !loading ? (
            <li className="px-3 py-2 text-muted-foreground">
              {policyUnavailable ? "Access policy unavailable" : "No matches"}
            </li>
          ) : null}
        </ul>
      ) : null}
    </div>
  );
}
