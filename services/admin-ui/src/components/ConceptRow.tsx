"use client";

import type { ConceptListItem } from "@opencg/shared";
import { useConceptPanel } from "@/lib/concept-panel";
import { cn } from "@/lib/utils";

export function ConceptRow({ concept }: { concept: ConceptListItem }) {
  const panel = useConceptPanel();
  return (
    <a
      href={`/graph?tab=concepts&concept=${concept.concept_id}`}
      onClick={(event) => {
        // A modified click opens the link in a new tab or window, as usual.
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        panel.open(concept.concept_id, event.currentTarget);
      }}
      className="grid grid-cols-[1fr_110px_100px] items-center gap-3 border-b px-2 py-2.5 text-sm text-foreground no-underline transition-colors hover:bg-accent/50"
    >
      <span className="min-w-0 break-words">
        <strong>{concept.name}</strong>
        <br />
        <small className="text-muted-foreground">{concept.aliases.join(", ") || "no aliases"}</small>
      </span>
      <span
        className={cn(
          concept.state === "confirmed"
            ? "text-success-fg"
            : concept.state === "candidate"
              ? "text-warning-fg"
              : "text-danger-fg"
        )}
      >
        {concept.state}
      </span>
      <span className="text-muted-foreground">{concept.confidence?.toFixed(2) ?? "n/a"}</span>
    </a>
  );
}
