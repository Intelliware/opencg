import { cn } from "@/lib/utils";

/** A relationship's confidence (0–1) as a short bar with its value as text. */
export function ConfidenceBar({ value, className }: { value: number; className?: string }) {
  const clamped = Math.min(Math.max(value, 0), 1);
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-xs text-fg-muted", className)} title="Confidence">
      <span className="sr-only">Confidence</span>
      <span aria-hidden className="h-1.5 w-12 overflow-hidden rounded-full bg-muted">
        <span className="block h-full rounded-full bg-fg-muted" style={{ width: `${clamped * 100}%` }} />
      </span>
      <span className="tabular-nums">{value.toFixed(2)}</span>
    </span>
  );
}

/** Confidence is worth showing only when the candidates in view differ in it. */
export function confidenceVaries(facets: { confidence_min: number | null; confidence_max: number | null } | undefined): boolean {
  if (!facets || facets.confidence_min === null || facets.confidence_max === null) return true;
  return facets.confidence_min !== facets.confidence_max;
}
