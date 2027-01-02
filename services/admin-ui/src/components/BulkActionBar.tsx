import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** What to do with the selected candidates; it sticks to the bottom of the list while any are selected. */
export function BulkActionBar({
  count,
  busy = false,
  onPromote,
  onReject,
  onClear,
  className,
}: {
  count: number;
  busy?: boolean;
  onPromote: () => void;
  onReject: () => void;
  onClear: () => void;
  className?: string;
}) {
  if (count === 0) return null;
  return (
    <div
      role="toolbar"
      aria-label="Selected candidates"
      className={cn(
        "sticky bottom-0 z-10 flex flex-wrap items-center gap-2 rounded-lg border bg-surface-panel px-3 py-2 shadow-2",
        className,
      )}
    >
      <span className="mr-auto text-sm font-medium" aria-live="polite">
        {count} selected
      </span>
      <Button size="sm" disabled={busy} onClick={onPromote}>
        Promote selected
      </Button>
      <Button size="sm" variant="outline" disabled={busy} onClick={onReject}>
        Reject selected
      </Button>
      <Button size="sm" variant="ghost" disabled={busy} onClick={onClear}>
        Clear
      </Button>
    </div>
  );
}
