import type { ReactNode } from "react";

import type { HierarchyItem } from "@/lib/ontology";
import { stateLabel } from "@/lib/ontology";
import { cn } from "@/lib/utils";

import { ConceptNameLink } from "./ConceptNameLink";

export interface ConceptHierarchyProps {
  broader: readonly HierarchyItem[];
  narrower: readonly HierarchyItem[];
  /** False when the vocabulary has no `broader` type: the section isn't rendered. */
  hasBroaderType?: boolean;
  /** A row menu (promote, demote, remove, re-type, flip), supplied by the page. */
  renderMenu?: (item: HierarchyItem) => ReactNode;
  className?: string;
}

function Column({ title, items, empty, renderMenu }: { title: string; items: readonly HierarchyItem[]; empty: string; renderMenu?: ConceptHierarchyProps["renderMenu"] }) {
  return (
    <div className="min-w-0">
      <h3 className="mb-1 text-sm font-medium">{title}</h3>
      {items.length ? (
        <ul className="space-y-1 text-sm">
          {items.map((item) => (
            <li key={item.edgeId} className="flex items-center gap-2">
              <ConceptNameLink conceptId={item.peer.concept_id} className="min-w-0 break-words">
                {item.peer.name}
              </ConceptNameLink>
              {item.state === "candidate" ? <span className="rounded border px-1 text-xs text-warning-fg">{stateLabel(item.state)}</span> : null}
              {renderMenu ? <span className="ml-auto shrink-0">{renderMenu(item)}</span> : null}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-fg-muted">{empty}</p>
      )}
    </div>
  );
}

/** The Broader and Narrower lists, read from `broader` relationships. */
export function ConceptHierarchy({ broader, narrower, hasBroaderType = true, renderMenu, className }: ConceptHierarchyProps) {
  if (!hasBroaderType) return null;
  return (
    <section aria-labelledby="concept-hierarchy" className={cn("rounded-lg border p-4", className)}>
      <h2 id="concept-hierarchy" className="mb-2 text-base font-semibold">
        Broader and narrower
      </h2>
      <div className="grid gap-4 sm:grid-cols-2">
        <Column title="Broader" items={broader} empty="No broader concepts to show" renderMenu={renderMenu} />
        <Column title="Narrower" items={narrower} empty="No narrower concepts to show" renderMenu={renderMenu} />
      </div>
    </section>
  );
}
