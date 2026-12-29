import { cn } from "@/lib/utils";

const STATE_BADGE: Record<string, string> = {
  confirmed: "bg-success-subtle text-success-fg",
  candidate: "bg-warning-subtle text-warning-fg",
  tombstoned: "bg-danger-subtle text-danger-fg",
};

/** A concept's or relationship's review state, in its state colour. */
export function StateBadge({ state, className }: { state: string; className?: string }) {
  return (
    <span className={cn("inline-flex rounded-md px-2 py-0.5 text-xs font-medium", STATE_BADGE[state] ?? "bg-muted", className)}>
      {state}
    </span>
  );
}
