import type { ReactNode } from "react";

import type { HierarchyItem, RelatedGroup } from "@/lib/ontology";
import { stateLabel } from "@/lib/ontology";
import { cn } from "@/lib/utils";

import { ConceptNameLink } from "./ConceptNameLink";
import { RelationshipTypeBadge } from "./RelationshipTypeBadge";

export interface ConceptRelationsProps {
  groups: readonly RelatedGroup[];
  /** A row menu (make broader, make narrower, re-type, remove), supplied by the page. */
  renderMenu?: (item: HierarchyItem) => ReactNode;
  className?: string;
}

/** The other neighbours, grouped by relationship type, each linking to its concept page. */
export function ConceptRelations({ groups, renderMenu, className }: ConceptRelationsProps) {
  return (
    <section aria-labelledby="concept-related" className={cn("rounded-lg border p-4", className)}>
      <h2 id="concept-related" className="mb-2 text-base font-semibold">
        Related
      </h2>
      {groups.length ? (
        <ul className="space-y-2 text-sm">
          {groups.map((group) => (
            <li key={group.type} className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <RelationshipTypeBadge type={group.type} />
              <ul className="flex min-w-0 flex-wrap gap-x-3 gap-y-1">
                {group.items.map((item) => (
                  <li key={item.edgeId} className="min-w-0 break-words">
                    <ConceptNameLink conceptId={item.peer.concept_id}>{item.peer.name}</ConceptNameLink>
                    {item.state === "candidate" ? <span className="ml-1 rounded border px-1 text-xs text-warning-fg">{stateLabel(item.state)}</span> : null}
                    {renderMenu ? <span className="ml-1 inline-block align-middle">{renderMenu(item)}</span> : null}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-fg-muted">No related concepts to show</p>
      )}
    </section>
  );
}
