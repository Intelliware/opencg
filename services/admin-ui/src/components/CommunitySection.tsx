import type { CommunitySummaryRef } from "@opencg/shared";
import { communitySlot } from "@/app/graph/graph-model";
import { Button } from "@/components/ui/button";

/**
 * The detail panel's Community section: the concept's community label and
 * visible size, its summary only when one was returned, and a control that
 * shows the whole community on the map.
 */
export function CommunitySection({
  community,
  summary,
  onShow,
}: {
  community: CommunitySummaryRef | null;
  summary?: string | null;
  onShow?: () => void;
}) {
  if (!community) {
    return (
      <section aria-label="Community" className="space-y-1 text-xs">
        <h3 className="font-medium">Community</h3>
        <p className="text-muted-foreground">Not in a community yet.</p>
      </section>
    );
  }
  const slot = communitySlot(community.id);
  return (
    <section aria-label="Community" className="space-y-1.5 text-xs">
      <h3 className="font-medium">Community</h3>
      <p className="flex items-center gap-1.5">
        <span
          aria-hidden
          className="h-2.5 w-2.5 shrink-0 rounded-full border"
          style={{
            backgroundColor: `hsl(var(--community-${slot}))`,
            borderColor: `hsl(var(--community-${slot}-fg))`,
          }}
        />
        <span className="min-w-0 truncate" title={community.label}>
          {community.label}
        </span>
        <span className="text-muted-foreground">· {community.size} in view</span>
      </p>
      {summary ? <p className="text-muted-foreground">{summary}</p> : null}
      {onShow ? (
        <Button type="button" size="sm" variant="outline" onClick={onShow}>
          Show community
        </Button>
      ) : null}
    </section>
  );
}
