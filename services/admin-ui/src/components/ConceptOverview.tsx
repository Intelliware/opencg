import type { ConceptKind } from "@opencg/shared";
import Link from "next/link";

import { cn } from "@/lib/utils";

export interface ConceptOverviewProps {
  description?: string | null;
  aliases: readonly string[];
  /** The concept's kind trail, top first; empty for an unkinded concept or a hidden kind. */
  trail: readonly ConceptKind[];
  className?: string;
}

/** The Definition section: the description, aliases and kind with its trail. */
export function ConceptOverview({ description, aliases, trail, className }: ConceptOverviewProps) {
  const kind = trail[trail.length - 1];
  return (
    <section aria-labelledby="concept-definition" className={cn("space-y-2 rounded-lg border p-4", className)}>
      <h2 id="concept-definition" className="text-base font-semibold">
        Definition
      </h2>
      {description ? (
        <p className="whitespace-pre-wrap break-words text-sm">{description}</p>
      ) : (
        <p className="text-sm text-fg-muted">No definition to show</p>
      )}
      <dl className="space-y-1 text-sm">
        <div className="flex flex-wrap gap-x-2">
          <dt className="text-fg-muted">Aliases:</dt>
          <dd className="min-w-0 break-words">{aliases.length ? aliases.join(", ") : "No aliases to show"}</dd>
        </div>
        <div className="flex flex-wrap gap-x-2">
          <dt className="text-fg-muted">Kind:</dt>
          <dd className="min-w-0 break-words">
            {kind ? (
              <>
                <Link href={`/ontology/kinds/${encodeURIComponent(kind.kind_id)}`}>{kind.name}</Link>
                {trail.length > 1 ? (
                  <span className="text-fg-muted">
                    {" "}
                    (
                    {trail.map((k, i) => (
                      <span key={k.kind_id}>
                        {i > 0 ? " › " : ""}
                        <Link href={`/ontology?kind=${encodeURIComponent(k.kind_id)}`}>{k.name}</Link>
                      </span>
                    ))}
                    )
                  </span>
                ) : null}
              </>
            ) : (
              "No kind"
            )}
          </dd>
        </div>
      </dl>
    </section>
  );
}
