import Link from "next/link";
import type { ConceptListItem } from "@opencg/shared";
import { cn } from "@/lib/utils";

export function ConceptRow({ concept }: { concept: ConceptListItem }) {
  return (
    <Link
      href={`/graph?concept_id=${concept.concept_id}`}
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
    </Link>
  );
}
