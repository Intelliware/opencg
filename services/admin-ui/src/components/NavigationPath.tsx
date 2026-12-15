import type { GraphPathVisit, SandboxFragment, SandboxGraphContextEvent } from "@opencg/shared";

import { ContextGraph } from "@/components/ContextGraph";
import { visitNumbers } from "@/lib/agent";
import { cn } from "@/lib/utils";

export interface NavigationPathProps {
  graph: SandboxGraphContextEvent;
  fragments?: readonly SandboxFragment[];
  /** The label (`N4` or `F2`) to emphasise, from a chosen report citation. */
  highlightedLabel?: string | null;
  selectedId?: string | null;
  onSelectNode?: (conceptId: string | null) => void;
  onSelectFragment?: (label: string) => void;
}

/**
 * Where the agent went: the run's graph with each node's visit numbers over it,
 * and the visits in order as a list a keyboard can walk. Computed by openCG.
 */
export function NavigationPath({ graph, fragments = [], highlightedLabel = null, selectedId = null, onSelectNode, onSelectFragment }: NavigationPathProps) {
  const path = graph.path ?? [];
  const titles = new Map(fragments.map((f) => [f.label, f.title || f.source_uri]));
  const nodeLabelled = new Map(graph.nodes.map((n) => [n.label, n]));
  const highlightedNode = highlightedLabel ? nodeLabelled.get(highlightedLabel) : undefined;

  const nameOf = (visit: GraphPathVisit) =>
    visit.kind === "node" ? (nodeLabelled.get(visit.label)?.name ?? visit.label) : (titles.get(visit.label) ?? visit.label);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-2">
        <h3 className="text-sm font-semibold">Navigation path</h3>
        <span className="text-xs text-fg-muted">Computed by openCG</span>
      </div>
      {path.length ? (
        <ol aria-label="Visits in order" className="space-y-1">
          {path.map((visit) => (
            <li
              key={visit.order}
              id={`visit-${visit.order}`}
              data-highlighted={visit.label === highlightedLabel || undefined}
              className={cn("rounded-md border text-sm", visit.label === highlightedLabel && "border-primary ring-2 ring-primary/40")}
            >
              <button
                type="button"
                onClick={() => {
                  if (visit.kind === "node") onSelectNode?.(nodeLabelled.get(visit.label)?.concept_id ?? null);
                  else onSelectFragment?.(visit.label);
                }}
                className="flex w-full flex-wrap items-baseline gap-x-2 rounded px-2 py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <span className="font-semibold">{visit.order}.</span>
                <span className="font-mono text-xs">{visit.label}</span>
                <span className="min-w-0 break-words">{nameOf(visit)}</span>
                <span className="ml-auto text-xs text-fg-muted">
                  {visit.kind === "fragment" ? "source" : "concept"}
                  {visit.step != null ? `, step ${visit.step}` : ""}
                </span>
              </button>
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-sm text-fg-muted">The agent has not visited anything yet.</p>
      )}
      <ContextGraph
        graph={graph}
        selectedId={selectedId}
        highlightedIds={new Set(highlightedNode ? [highlightedNode.concept_id] : [])}
        onSelect={onSelectNode}
        visitNumbers={visitNumbers(graph)}
        retrievalNote={false}
      />
    </div>
  );
}
