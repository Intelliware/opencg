import type { ConceptKind, ConceptListItem } from "@opencg/shared";
import { ConceptNameLink } from "./ConceptNameLink";
import { stateClass, stateLabel } from "@/lib/ontology";
import { cn } from "@/lib/utils";

export interface OntologyConceptRowProps {
  concept: ConceptListItem;
  /** Shown in search results, where rows from several kinds share a list. */
  kind?: Pick<ConceptKind, "kind_id" | "name"> | null;
  className?: string;
}

/** A concept in a list: its name, up to three aliases and its state, linking to its page. */
export function OntologyConceptRow({ concept, kind, className }: OntologyConceptRowProps) {
  const aliases = concept.aliases.slice(0, 3);
  return (
    <ConceptNameLink
      conceptId={concept.concept_id}
      className={cn(
        "grid grid-cols-[1fr_auto] items-center gap-3 border-b px-2 py-2.5 text-sm text-foreground no-underline transition-colors hover:bg-accent/50",
        className,
      )}
    >
      <span className="min-w-0 break-words">
        <strong className="font-medium">{concept.name}</strong>
        {kind ? <span className="ml-2 text-xs text-fg-muted">{kind.name}</span> : null}
        {aliases.length ? <span className="mt-0.5 block text-xs text-fg-muted">{aliases.join(", ")}</span> : null}
      </span>
      <span className={cn("text-xs font-medium", stateClass(concept.state))}>{stateLabel(concept.state)}</span>
    </ConceptNameLink>
  );
}
