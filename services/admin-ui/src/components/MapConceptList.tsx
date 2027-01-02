"use client";

import { useMemo } from "react";

import { StateBadge } from "@/components/StateBadge";
import { cn } from "@/lib/utils";

export interface MapConcept {
  id: string;
  name: string;
  state: string;
  /** Distinct concepts it connects to on the map. */
  connections: number;
}

/**
 * The concepts on the map as a list: the canvas's text alternative and its
 * keyboard path. Activating a row does what clicking its node does.
 */
export function MapConceptList({
  concepts,
  currentId,
  onSelect,
  className,
}: {
  concepts: readonly MapConcept[];
  currentId: string | null;
  onSelect: (conceptId: string, trigger: HTMLElement) => void;
  className?: string;
}) {
  const sorted = useMemo(
    () => [...concepts].sort((a, b) => b.connections - a.connections || a.name.localeCompare(b.name)),
    [concepts],
  );
  return (
    <section aria-labelledby="map-concepts-heading" className={cn("flex min-h-0 flex-col rounded-lg border", className)}>
      <h3 id="map-concepts-heading" className="border-b px-3 py-2 text-sm font-medium">
        Concepts on this map ({concepts.length})
      </h3>
      {sorted.length ? (
        <ul className="min-h-0 flex-1 overflow-y-auto p-1">
          {sorted.map((concept) => (
            <li key={concept.id}>
              <button
                type="button"
                aria-current={concept.id === currentId ? "true" : undefined}
                onClick={(event) => onSelect(concept.id, event.currentTarget)}
                className={cn(
                  "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  concept.id === currentId && "bg-accent font-medium",
                )}
              >
                <span className="min-w-0 flex-1 truncate">{concept.name}</span>
                <StateBadge state={concept.state} className="shrink-0" />
                <span className="w-24 shrink-0 text-right text-xs text-fg-muted">
                  {concept.connections} {concept.connections === 1 ? "connection" : "connections"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-3 py-2 text-sm text-fg-muted">Nothing on the map yet.</p>
      )}
    </section>
  );
}
