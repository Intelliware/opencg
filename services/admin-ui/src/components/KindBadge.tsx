import type { ConceptKind } from "@opencg/shared";

import { originLabel, stateClass, stateLabel } from "@/lib/ontology";
import { cn } from "@/lib/utils";

export interface KindBadgeProps {
  kind: Pick<ConceptKind, "name" | "state" | "origin">;
  /** Show the state as text; confirmed kinds are the norm, so it defaults to candidates only. */
  showState?: "always" | "candidate";
  showOrigin?: boolean;
  className?: string;
}

/** A kind's name, with its state (and optionally its origin) as text, never colour alone. */
export function KindBadge({ kind, showState = "candidate", showOrigin = false, className }: KindBadgeProps) {
  const stateShown = showState === "always" || kind.state !== "confirmed";
  return (
    <span className={cn("inline-flex min-w-0 flex-wrap items-baseline gap-x-1.5 text-sm", className)}>
      <span className="min-w-0 break-words font-medium">{kind.name}</span>
      {stateShown ? (
        <span className={cn("rounded border px-1.5 text-xs font-medium", stateClass(kind.state))}>{stateLabel(kind.state)}</span>
      ) : null}
      {showOrigin ? <span className="text-xs text-fg-muted">{originLabel(kind.origin)}</span> : null}
    </span>
  );
}
