import Link from "next/link";
import type { VectorSearchHit } from "@opencg/shared";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface VectorHitProps {
  hit: VectorSearchHit;
  rank: number;
  /** The search for this passage's text; "More like this" shows only with it. */
  moreLikeThisHref?: string;
  className?: string;
}

/** One passage of a vector search: its rank, snippet and score, a link to the passage and "More like this". */
export function VectorHit({ hit, rank, moreLikeThisHref, className }: VectorHitProps) {
  return (
    <div
      data-testid="vector-passage"
      className={cn("grid grid-cols-[2rem_minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1", className)}
    >
      <span className="font-mono text-[13px] text-muted-foreground">#{rank}</span>
      <div className="min-w-0">
        {hit.parent_entity_id ? (
          <Link
            href={`/entities/${hit.entity_id}`}
            prefetch={false}
            className="inline-flex min-h-[24px] items-center text-xs font-medium text-primary underline-offset-4 hover:underline"
          >
            {hit.chunk_index == null ? "Open passage" : `Passage ${hit.chunk_index + 1}`}
          </Link>
        ) : null}
        <p className="break-words text-[13px] leading-relaxed text-foreground/80">{hit.snippet}</p>
      </div>
      <div className="flex flex-col items-end gap-1.5">
        <span className="font-mono text-base font-semibold">{hit.score.toFixed(4)}</span>
        {moreLikeThisHref ? (
          <Link
            href={moreLikeThisHref}
            prefetch={false}
            className={cn(buttonVariants({ variant: "outline", size: "sm" }), "text-xs text-primary")}
          >
            More like this
          </Link>
        ) : null}
      </div>
    </div>
  );
}
