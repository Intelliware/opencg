import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import { SparkAreaChart } from "@tremor/react";

import { ErrorState } from "@/components/ErrorState";
import { OverviewCard } from "@/components/OverviewCard";
import { cn } from "@/lib/utils";

export interface StatCardProps {
  label: string;
  /** Preformatted values such as "200+" are strings. */
  value: string | number;
  /** Where the card's title links to. */
  href?: string;
  /** What the number counts. */
  caption?: string;
  delta?: number;
  deltaLabel?: string;
  spark?: { x: string; y: number }[];
  loading?: boolean;
  /** The failed read, named: "Ingestion didn't answer." Shown instead of any number. */
  error?: string;
}

export function StatCard({ label, value, href, caption, delta, deltaLabel, spark, loading, error }: StatCardProps) {
  return (
    <OverviewCard
      title={label}
      href={href}
      caption={caption}
      size="stat"
      state={loading ? "loading" : error ? "error" : "loaded"}
      error={<ErrorState variant="card" title="Couldn't load" description={error} />}
    >
      <div className="flex items-end justify-between gap-2">
        <div>
          <div className="text-2xl font-semibold tabular-nums">{value}</div>
          {delta !== undefined && (
            <div
              className={cn(
                "mt-1 flex items-center gap-1 text-xs",
                delta >= 0 ? "text-success-fg" : "text-danger-fg",
              )}
            >
              {delta >= 0 ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}
              {Math.abs(delta).toLocaleString()}%{deltaLabel ? ` ${deltaLabel}` : ""}
            </div>
          )}
        </div>
        {spark && spark.length > 1 && (
          <SparkAreaChart data={spark} index="x" categories={["y"]} colors={["chart-1"]} className="h-10 w-24" />
        )}
      </div>
    </OverviewCard>
  );
}
