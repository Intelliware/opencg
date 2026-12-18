import Link from "next/link";
import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** Fixed heights, so a card never changes size as its data arrives (design D1). */
export const OVERVIEW_CARD_HEIGHT = { stat: "h-32", panel: "h-80" } as const;
export type OverviewCardSize = keyof typeof OVERVIEW_CARD_HEIGHT;
export type OverviewCardState = "loaded" | "loading" | "empty" | "error";

export interface OverviewCardProps {
  /** The card's `h2`. With `href`, it is the link, stretched over the whole card. */
  title: string;
  href?: string;
  /** What the number or list counts. Under the value on a stat card, under the title on a panel. */
  caption?: string;
  size: OverviewCardSize;
  state?: OverviewCardState;
  /** Shown when `state` is `empty`. */
  empty?: ReactNode;
  /** Shown when `state` is `error`: an `ErrorState` with `variant="card"`. */
  error?: ReactNode;
  /** Shown when `state` is `loaded`. Links and buttons inside need `relative z-10` to sit above the stretched title link. */
  children?: ReactNode;
  className?: string;
}

/**
 * The overview's card frame: fixed height in every state, a title that is the
 * card's link, and loaded, loading, empty and error content. The link's name is
 * exactly the title, so it never changes with the data (WCAG 2.5.3).
 */
export function OverviewCard({
  title,
  href,
  caption,
  size,
  state = "loaded",
  empty,
  error,
  children,
  className,
}: OverviewCardProps) {
  const captionNode = caption ? <p className="truncate text-xs text-fg-muted">{caption}</p> : null;
  return (
    <section
      className={cn(
        "relative flex min-w-0 flex-col overflow-hidden rounded-xl border bg-card p-4 text-card-foreground shadow",
        "focus-within:ring-1 focus-within:ring-ring",
        href && "transition-colors hover:bg-accent/40",
        OVERVIEW_CARD_HEIGHT[size],
        className,
      )}
    >
      <h2 className="truncate text-xs font-medium uppercase tracking-wide text-fg-muted">
        {href ? (
          <Link href={href} className="after:absolute after:inset-0 focus-visible:outline-none">
            {title}
          </Link>
        ) : (
          title
        )}
      </h2>
      {size === "panel" ? captionNode : null}
      <div className="mt-2 flex min-h-0 flex-1 flex-col">
        {state === "loading" ? (
          <OverviewCardSkeleton size={size} />
        ) : state === "error" ? (
          error
        ) : state === "empty" ? (
          <div className="text-sm text-fg-muted">{empty}</div>
        ) : (
          children
        )}
      </div>
      {size === "stat" && state !== "error" ? captionNode : null}
    </section>
  );
}

function OverviewCardSkeleton({ size }: { size: OverviewCardSize }) {
  return (
    <div aria-busy="true" className="flex flex-1 flex-col gap-2">
      <span className="sr-only">Loading…</span>
      {size === "stat" ? (
        <Skeleton className="h-8 w-24" />
      ) : (
        Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-6 w-full" />)
      )}
    </div>
  );
}
