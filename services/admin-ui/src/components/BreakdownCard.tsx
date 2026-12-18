import { Children, cloneElement, isValidElement, type ReactElement, type ReactNode } from "react";

import { ErrorState } from "@/components/ErrorState";
import { OverviewCard } from "@/components/OverviewCard";

/** The chart tokens a series can use; the swatch classes are spelled out so Tailwind sees them. */
const SWATCH = {
  "chart-1": "bg-chart-1",
  "chart-2": "bg-chart-2",
  "chart-3": "bg-chart-3",
  "chart-4": "bg-chart-4",
  "chart-5": "bg-chart-5",
} as const;

export interface BreakdownSeries {
  name: string;
  color: keyof typeof SWATCH;
}

export interface BreakdownCardProps {
  title: string;
  /** Where the card's title links to. */
  href?: string;
  /** What the chart counts and over what period. Shown under the title. */
  description?: string;
  /**
   * The chart's series. With more than one, the card draws its own legend:
   * Tremor's legend is always turned off (its markup fails the `list` rules).
   */
  series?: BreakdownSeries[];
  /** A sentence for screen readers, in place of the chart (design D3). Visually hidden. */
  summary?: string;
  /** A Tremor chart (BarChart, AreaChart, DonutChart, ...) */
  children: ReactNode;
  loading?: boolean;
  /** The failed read, named. Shown instead of the chart. */
  error?: string;
}

export function BreakdownCard({ title, href, description, series, summary, children, loading, error }: BreakdownCardProps) {
  // Tremor's own legend is always off; the card draws one when it's needed.
  const chart = Children.map(children, (child) =>
    isValidElement(child) ? cloneElement(child as ReactElement<{ showLegend?: boolean }>, { showLegend: false }) : child,
  );
  return (
    <OverviewCard
      title={title}
      href={href}
      caption={description}
      size="panel"
      state={loading ? "loading" : error ? "error" : "loaded"}
      error={<ErrorState variant="card" title="Couldn't load" description={error} />}
    >
      {summary ? <p className="sr-only">{summary}</p> : null}
      {series && series.length > 1 ? (
        <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-muted">
          {series.map((s) => (
            <li key={s.name} className="flex items-center gap-1.5">
              <span className={`inline-block h-2.5 w-2.5 rounded-sm ${SWATCH[s.color]}`} aria-hidden />
              {s.name}
            </li>
          ))}
        </ul>
      ) : null}
      {chart}
    </OverviewCard>
  );
}
