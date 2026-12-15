"use client";

import type { CommunitySummaryRef } from "@opencg/shared";
import { communitySlot } from "@/app/graph/graph-model";
import { cn } from "@/lib/utils";

/**
 * The communities in view, each with its map colour, label and visible size.
 * Choosing one highlights its nodes; choosing it again clears the highlight.
 */
export function CommunityLegend({
  communities,
  activeId,
  onSelect,
  className,
}: {
  communities: readonly CommunitySummaryRef[];
  activeId: string | null;
  onSelect: (communityId: string | null) => void;
  className?: string;
}) {
  if (!communities.length) return null;
  return (
    <ul aria-label="Communities in view" className={cn("flex flex-wrap gap-1.5", className)}>
      {communities.map((community) => {
        const slot = communitySlot(community.id);
        const active = activeId === community.id;
        return (
          <li key={community.id}>
            <button
              type="button"
              aria-pressed={active}
              onClick={() => onSelect(active ? null : community.id)}
              className={cn(
                "inline-flex max-w-[16rem] items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                active ? "border-border-strong bg-accent font-medium" : "border-border",
              )}
            >
              <span
                aria-hidden
                className="h-2.5 w-2.5 shrink-0 rounded-full border"
                style={{
                  backgroundColor: `hsl(var(--community-${slot}))`,
                  borderColor: `hsl(var(--community-${slot}-fg))`,
                }}
              />
              <span className="truncate">{community.label}</span>
              <span className="text-muted-foreground">{community.size}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
