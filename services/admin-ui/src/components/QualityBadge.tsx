import { cn } from "@/lib/utils";

/** Below this many ratings the score is shown as provisional (add-document-understanding D7). */
export const PROVISIONAL_BELOW = 3;

export interface QualityBadgeProps {
  /** Mean of each rater's latest score on the current understanding; null until rated. */
  score?: number | null;
  count?: number | null;
  className?: string;
}

/** "4.2 · 5 ratings", "Provisional · 2 ratings" or "Not rated yet". */
export function qualityText(score?: number | null, count?: number | null): string {
  const n = count ?? 0;
  if (score == null || n === 0) return "Not rated yet";
  const ratings = `${n} rating${n === 1 ? "" : "s"}`;
  if (n < PROVISIONAL_BELOW) return `Provisional · ${ratings}`;
  return `${score.toFixed(1)} · ${ratings}`;
}

/** A document's quality score as a small badge; nothing for an unrated document. */
export function QualityBadge({ score, count, className }: QualityBadgeProps) {
  const n = count ?? 0;
  if (score == null || n === 0) return null;
  const provisional = n < PROVISIONAL_BELOW;
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-0.5 rounded border px-1.5 py-px font-mono text-[11px] leading-4",
        provisional
          ? "border-dashed text-muted-foreground"
          : score >= 4
            ? "border-emerald-600/40 text-emerald-700 dark:text-emerald-300"
            : score < 2.5
              ? "border-red-600/40 text-red-700 dark:text-red-300"
              : "text-foreground",
        className,
      )}
      title={`Quality (from ratings of its understanding): ${qualityText(score, n)}`}
      data-testid="quality-badge"
    >
      <span aria-hidden="true">★</span>
      {score.toFixed(1)}
      <span className="sr-only">
        {" "}
        quality, {provisional ? "provisional, " : ""}
        {n} rating{n === 1 ? "" : "s"}
      </span>
    </span>
  );
}
