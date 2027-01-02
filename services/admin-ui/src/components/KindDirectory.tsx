import type { ConceptKind } from "@opencg/shared";
import Link from "next/link";

import { cn } from "@/lib/utils";

import { KindBadge } from "./KindBadge";

export interface KindDirectoryProps {
  /** Top-level kinds, in display order. */
  kinds: readonly ConceptKind[];
  className?: string;
}

/** Each top-level kind's name and definition, linking to its concepts. Shown when no kind is selected. */
export function KindDirectory({ kinds, className }: KindDirectoryProps) {
  if (!kinds.length) return <p className={cn("text-sm text-fg-muted", className)}>No kinds to show</p>;
  return (
    <ul className={cn("divide-y rounded-md border", className)}>
      {kinds.map((kind) => (
        <li key={kind.kind_id}>
          <Link
            href={`/ontology?kind=${encodeURIComponent(kind.kind_id)}`}
            className="block px-3 py-2.5 text-foreground no-underline hover:bg-accent/50"
          >
            <KindBadge kind={kind} />
            {kind.definition ? <span className="mt-0.5 block break-words text-sm text-fg-muted">{kind.definition}</span> : null}
          </Link>
        </li>
      ))}
    </ul>
  );
}
